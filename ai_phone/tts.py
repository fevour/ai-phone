"""Text-to-speech with real time-stretching and a disk cache.

``tempo`` mode uses ffmpeg's ``atempo`` filter, which slows speech without
changing pitch (best intelligibility). ``pitch`` mode uses ``asetrate``, the
same idea as the original pydub ``frame_rate`` trick: the voice gets slower and
deeper. ``atempo`` only accepts 0.5-2.0 per instance, so factors outside that
range use chains such as ``atempo=0.5,atempo=0.5`` for 0.25x or
``atempo=2,atempo=2`` for 4x.

Every rendered clip is cached on disk by (text, language, mode, speed), so
replaying an answer or repeating a preview skips the network round-trip.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from . import audio
from .config import Settings

FALLBACK_SAMPLE_RATE = 24000  # what gTTS normally produces
CACHE_VERSION = 2


def atempo_chain(factor: float) -> str:
    """Build an atempo chain for speeds from 0.2x to 4x."""
    factor = float(factor)
    if not 0.2 <= factor <= 4.0:
        raise ValueError("speed factor must be between 0.2 and 4.0")

    parts: list[float] = []
    remaining = factor
    while remaining > 2.0 + 1e-6:
        parts.append(2.0)
        remaining /= 2.0
    while remaining < 0.5 - 1e-6:
        parts.append(0.5)
        remaining /= 0.5
    parts.append(round(remaining, 4))
    return ",".join(f"atempo={part:g}" for part in parts)


def _probe_sample_rate(path: Path) -> int:
    probe = audio.ffprobe_path()
    if probe is None:
        return FALLBACK_SAMPLE_RATE
    try:
        result = subprocess.run(
            [
                probe,
                "-v",
                "error",
                "-select_streams",
                "a:0",
                "-show_entries",
                "stream=sample_rate",
                "-of",
                "default=nw=1:nk=1",
                str(path),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        return int(result.stdout.strip().splitlines()[0])
    except Exception:
        return FALLBACK_SAMPLE_RATE


class TTSCache:
    """Tiny content-addressed WAV cache with mtime-based LRU eviction."""

    def __init__(self, directory: Path | str, max_files: int = 200) -> None:
        self.directory = Path(directory)
        self.max_files = max(1, int(max_files))

    @classmethod
    def default(cls, cache_dir: str | None = None) -> TTSCache:
        if cache_dir:
            base = Path(cache_dir).expanduser()
        else:
            base = Path(tempfile.gettempdir()) / "ai_phone_cache"
        return cls(base)

    def key(self, payload: dict[str, object]) -> str:
        blob = json.dumps(payload, sort_keys=True, ensure_ascii=True)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()

    def path_for(self, payload: dict[str, object]) -> Path:
        return self.directory / f"{self.key(payload)}.wav"

    def get(self, payload: dict[str, object]) -> Path | None:
        path = self.path_for(payload)
        try:
            if path.exists() and path.stat().st_size > 0:
                os.utime(path, None)  # mark as recently used
                return path
        except OSError:
            return None
        return None

    def put(self, payload: dict[str, object], source: Path) -> Path:
        self.directory.mkdir(parents=True, exist_ok=True)
        target = self.path_for(payload)
        temp = target.with_suffix(".tmp")
        shutil.copyfile(source, temp)
        os.replace(temp, target)
        self._evict()
        return target

    def _evict(self) -> None:
        try:
            files = sorted(self.directory.glob("*.wav"), key=lambda item: item.stat().st_mtime)
        except OSError:
            return
        for old in files[: max(0, len(files) - self.max_files)]:
            try:
                old.unlink()
            except OSError:
                pass

    def count(self) -> int:
        try:
            return sum(1 for _ in self.directory.glob("*.wav"))
        except OSError:
            return 0

    def clear(self) -> None:
        shutil.rmtree(self.directory, ignore_errors=True)


class Speaker:
    """gTTS synthesis -> ffmpeg time-stretch -> playback on the headset."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._dir = Path(tempfile.mkdtemp(prefix="ai_phone_"))
        self._counter = 0
        self.cache = TTSCache.default(settings.cache_dir) if settings.cache_enabled else None
        self.last_cache_hit = False

    @property
    def workdir(self) -> Path:
        return self._dir

    def render(
        self,
        text: str,
        speed: float | None = None,
        mode: str | None = None,
    ) -> Path:
        """Return a slowed WAV file for ``text`` without playing it."""
        factor = max(0.2, min(4.0, float(self.settings.speed if speed is None else speed)))
        mode = mode or self.settings.tts_mode
        clean_text = (text or "").strip()
        if not clean_text:
            raise ValueError("cannot synthesize empty text")

        key = {
            "v": CACHE_VERSION,
            "text": clean_text,
            "lang": self.settings.tts_lang,
            "mode": mode,
            "speed": round(factor, 4),
        }
        cached = self.cache.get(key) if self.cache else None
        if cached is not None:
            target = self._next_path(".wav")
            shutil.copyfile(cached, target)
            self.last_cache_hit = True
            return target

        self.last_cache_hit = False
        source = self._synthesize(clean_text, mode)
        wav = self._stretch(source, factor, mode)
        if self.cache:
            try:
                self.cache.put(key, wav)
            except OSError:
                pass  # a read-only cache dir must never break speech
        return wav

    def speak(self, text: str, speed: float | None = None) -> Path:
        """Render and play ``text`` on the configured output device."""
        factor = max(0.2, min(4.0, float(self.settings.speed if speed is None else speed)))
        mode = self.settings.tts_mode
        started = time.perf_counter()
        wav = self.render(text, speed=factor)
        if mode == "native":
            rate_note = f"{factor:.2f}x (native slow voice)"
        else:
            rate_note = f"{factor:.2f}x ({mode})"
        cache_note = " [cached]" if self.last_cache_hit else ""
        print(f"[tts] {audio.wav_seconds(wav):.1f}s of speech, {rate_note}{cache_note}")
        audio.play(wav, device=self.settings.output_device)
        print(f"[tts] played in {time.perf_counter() - started:.1f}s")
        return wav

    def _next_path(self, suffix: str) -> Path:
        self._counter += 1
        return self._dir / f"clip_{self._counter:03d}{suffix}"

    def _synthesize(self, text: str, mode: str = "tempo") -> Path:
        try:
            from gtts import gTTS
        except ImportError as exc:
            raise RuntimeError("gTTS is missing. Install it with: pip install gTTS") from exc

        text = (text or "").strip()
        if not text:
            raise ValueError("cannot synthesize empty text")

        target = self._next_path(".mp3")
        last_error: Exception | None = None
        for attempt in range(3):
            try:
                gTTS(
                    text=text,
                    lang=self.settings.tts_lang,
                    slow=(mode == "native"),
                ).save(str(target))
                if target.exists() and target.stat().st_size > 0:
                    return target
                last_error = RuntimeError("gTTS produced an empty file")
            except Exception as exc:  # network hiccups are common
                last_error = exc
            if attempt < 2:
                time.sleep(1.0 * (attempt + 1))

        raise RuntimeError(f"gTTS failed after 3 attempts: {last_error}")

    def _stretch(self, source: Path, factor: float, mode: str) -> Path:
        factor = max(0.2, min(4.0, float(factor)))
        target = self._next_path(".wav")

        if abs(factor - 1.0) < 0.01:
            filter_chain = "anull"
        elif mode == "pitch":
            rate = _probe_sample_rate(source)
            filter_chain = f"asetrate={int(rate * factor)},aresample={rate}"
        else:
            filter_chain = atempo_chain(factor)

        command = [
            audio.ffmpeg_path(),
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(source),
            "-filter:a",
            filter_chain,
            "-ar",
            str(FALLBACK_SAMPLE_RATE),
            "-ac",
            "1",
            str(target),
        ]
        result = subprocess.run(command, capture_output=True, text=True, check=False)
        if result.returncode != 0 or not target.exists():
            raise RuntimeError(
                f"ffmpeg could not slow the audio: {result.stderr.strip() or 'unknown error'}"
            )
        return target

    def close(self) -> None:
        """Delete temporary audio, unless AI_PHONE_KEEP_AUDIO is set."""
        if self.settings.keep_audio:
            print(f"[tts] generated audio kept in {self._dir}")
            return
        shutil.rmtree(self._dir, ignore_errors=True)

    def __enter__(self) -> Speaker:
        return self

    def __exit__(self, *_exc) -> None:
        self.close()
