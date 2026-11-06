"""Text-to-speech with real time-stretching.

``tempo`` mode uses ffmpeg's ``atempo`` filter, which slows speech without
changing pitch (best intelligibility). ``pitch`` mode uses ``asetrate``, the
same idea as the original pydub ``frame_rate`` trick: the voice gets slower and
deeper. ``atempo`` only accepts 0.5-2.0 per instance, so factors below 0.5 are
split into a chain such as ``atempo=0.5,atempo=0.6`` for 0.30x.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from . import audio
from .config import Settings

FALLBACK_SAMPLE_RATE = 24000  # what gTTS normally produces


def atempo_chain(factor: float) -> str:
    """Build an atempo filter chain that reaches ``factor`` (0.2-1.0)."""
    if factor <= 0:
        raise ValueError("speed factor must be positive")

    parts: list[float] = []
    remaining = min(1.0, factor)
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


class Speaker:
    """gTTS synthesis -> ffmpeg time-stretch -> playback on the headset."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._dir = Path(tempfile.mkdtemp(prefix="ai_phone_"))
        self._counter = 0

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
        factor = float(self.settings.speed if speed is None else speed)
        mode = mode or self.settings.tts_mode
        source = self._synthesize(text, mode)
        return self._stretch(source, factor, mode)

    def speak(self, text: str, speed: float | None = None) -> Path:
        """Render and play ``text`` on the configured output device."""
        factor = float(self.settings.speed if speed is None else speed)
        mode = self.settings.tts_mode
        started = time.perf_counter()
        wav = self.render(text, speed=factor)
        if mode == "native":
            rate_note = "native slow (gTTS slow=True)"
        else:
            rate_note = f"{factor:.2f}x ({mode})"
        print(f"[tts] {audio.wav_seconds(wav):.1f}s of speech, {rate_note}")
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
            raise RuntimeError(
                "gTTS is missing. Install it with: pip install gTTS"
            ) from exc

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
        factor = max(0.2, min(1.0, float(factor)))
        target = self._next_path(".wav")

        if mode == "native" or abs(factor - 1.0) < 0.01:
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
