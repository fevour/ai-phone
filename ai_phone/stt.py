"""Microphone capture with voice-activity detection, plus transcription.

Capture uses sounddevice rather than PyAudio: it ships PortAudio wheels, lets us
select the Bluetooth headset by index, and avoids the PyAudio build problems on
newer Python versions.

Transcription supports live microphone captures (:meth:`Transcriber.transcribe`)
and uploaded media files such as browser recordings (:meth:`Transcriber.transcribe_media`).
"""

from __future__ import annotations

import os
import subprocess
import tempfile
import time
import wave
from collections import deque
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .audio import AudioError, ffmpeg_path, sounddevice


@dataclass
class ListenResult:
    """Raw 16-bit mono PCM captured from the microphone."""

    audio: np.ndarray
    sample_rate: int

    @property
    def seconds(self) -> float:
        return len(self.audio) / float(self.sample_rate)


def _rms(samples: np.ndarray) -> float:
    if samples.size == 0:
        return 0.0
    values = samples.astype(np.float64)
    return float(np.sqrt(np.mean(values * values)))


class Listener:
    """Push-to-talk style capture: waits for speech, stops after silence."""

    def __init__(
        self,
        sample_rate: int = 16000,
        device: int | None = None,
        silence_ms: int = 900,
        listen_timeout: float = 12.0,
        phrase_limit: float = 15.0,
    ) -> None:
        self.sample_rate = int(sample_rate)
        self.device = device
        self.silence_ms = int(silence_ms)
        self.listen_timeout = float(listen_timeout)
        self.phrase_limit = float(phrase_limit)
        self._threshold: float | None = None

    def listen(self, prompt: str = "Listening") -> ListenResult | None:
        """Block until one utterance is captured, or return None on timeout."""
        sd = sounddevice()
        rate = self._select_sample_rate()
        block = max(1, int(rate * 0.03))
        block_seconds = block / float(rate)
        max_blocks = max(1, int(self.phrase_limit / block_seconds))
        pre_roll = deque(maxlen=max(1, int(0.30 / block_seconds)))

        try:
            with sd.InputStream(
                samplerate=rate,
                channels=1,
                dtype="int16",
                blocksize=block,
                device=self.device,
            ) as stream:
                threshold = self._get_threshold(stream, rate)
                print(f"[mic] {prompt}... (speak now)")

                frames: list[np.ndarray] = []
                listening_since = time.monotonic()
                speaking = False
                silent_blocks = 0

                while True:
                    chunk, _overflowed = stream.read(block)
                    samples = chunk[:, 0]
                    level = _rms(samples)

                    if not speaking:
                        pre_roll.append(samples.copy())
                        if level >= threshold:
                            speaking = True
                            frames.extend(pre_roll)
                            pre_roll.clear()
                        elif time.monotonic() - listening_since >= self.listen_timeout:
                            print("[mic] no speech detected")
                            return None
                    else:
                        frames.append(samples.copy())
                        if level < threshold * 0.8:
                            silent_blocks += 1
                        else:
                            silent_blocks = 0

                        if silent_blocks * block_seconds * 1000.0 >= self.silence_ms:
                            break
                        if len(frames) >= max_blocks:
                            break

        except AudioError:
            raise
        except Exception as exc:
            raise AudioError(f"Microphone capture failed: {exc}") from exc

        if not frames:
            return None

        audio = np.concatenate(frames)
        result = ListenResult(audio=audio, sample_rate=rate)
        if result.seconds < 0.25:
            print("[mic] utterance too short, ignored")
            return None
        print(f"[mic] captured {result.seconds:.1f}s")
        return result

    def _select_sample_rate(self) -> int:
        """Bluetooth HFP mics often reject 16 kHz; pick the first rate that works."""
        sd = sounddevice()
        candidates = [self.sample_rate]
        try:
            if self.device is None:
                info = sd.query_devices(kind="input")
            else:
                info = sd.query_devices(self.device)
            default_rate = int(info["default_samplerate"])
            for rate in (default_rate, 48000, 44100, 16000, 8000):
                if rate not in candidates:
                    candidates.append(rate)
        except Exception:
            pass

        for rate in candidates:
            try:
                sd.check_input_settings(
                    device=self.device, samplerate=rate, channels=1, dtype="int16"
                )
                return rate
            except Exception:
                continue

        return self.sample_rate

    def _get_threshold(self, stream, rate: int) -> float:
        """Estimate the ambient noise floor once, then reuse it for the session."""
        if self._threshold is not None:
            return self._threshold

        block = max(1, int(rate * 0.03))
        block_seconds = block / float(rate)
        needed = max(1, int(0.8 / block_seconds))
        print("[mic] calibrating ambient noise...")
        levels = []
        for _ in range(needed):
            chunk, _ = stream.read(block)
            levels.append(_rms(chunk[:, 0]))

        # 20th percentile ignores a cough or a word spoken during calibration.
        floor = float(np.percentile(levels, 20)) if levels else 0.0
        self._threshold = max(120.0, floor * 2.5)
        return self._threshold


def convert_to_wav(source: Path, target: Path, sample_rate: int = 16000) -> Path:
    """Convert any media file to 16-bit mono PCM WAV using ffmpeg."""
    command = [
        ffmpeg_path(),
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(source),
        "-ar",
        str(int(sample_rate)),
        "-ac",
        "1",
        "-c:a",
        "pcm_s16le",
        str(target),
    ]
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    if result.returncode != 0 or not target.exists() or target.stat().st_size <= 44:
        raise AudioError(f"Could not decode audio file: {result.stderr.strip() or 'unknown error'}")
    return target


class Transcriber:
    """Thin wrapper over SpeechRecognition backends."""

    def __init__(
        self,
        language: str = "en-US",
        backend: str = "google",
        api_key: str | None = None,
    ) -> None:
        self.language = language
        self.backend = backend
        self.api_key = api_key

    def transcribe(self, result: ListenResult) -> str | None:
        return self._recognize(result.audio.tobytes(), result.sample_rate)

    def transcribe_media(self, path: Path | str) -> str | None:
        """Transcribe a WAV/WebM/OGG/MP4 file recorded elsewhere (e.g. a browser)."""
        source = Path(path)
        if not source.exists():
            raise AudioError(f"Audio file not found: {source}")
        with tempfile.TemporaryDirectory(prefix="ai_phone_stt_") as tmp:
            wav_path = convert_to_wav(source, Path(tmp) / "input.wav", 16000)
            with wave.open(str(wav_path), "rb") as handle:
                frames = handle.readframes(handle.getnframes())
                rate = handle.getframerate() or 16000
        return self._recognize(frames, rate)

    def _recognize(self, pcm_bytes: bytes, sample_rate: int) -> str | None:
        try:
            import speech_recognition as sr
        except ImportError as exc:
            raise AudioError(
                "SpeechRecognition is missing. Install it with: pip install SpeechRecognition"
            ) from exc

        recognizer = sr.Recognizer()
        audio_data = sr.AudioData(pcm_bytes, int(sample_rate), 2)

        try:
            if self.backend == "whisper":
                text = recognizer.recognize_whisper(
                    audio_data, language=self.language.split("-")[0]
                )
            elif self.backend == "whisper_api":
                text = self._recognize_whisper_api(recognizer, audio_data)
            else:
                text = recognizer.recognize_google(audio_data, language=self.language)
        except sr.UnknownValueError:
            print("[stt] speech was not intelligible")
            return None
        except sr.RequestError as exc:
            print(f"[stt] recognition service unavailable: {exc}")
            return None
        except Exception as exc:
            print(f"[stt] error: {exc}")
            return None

        text = (text or "").strip()
        return text or None

    def _recognize_whisper_api(self, recognizer, audio_data) -> str:
        """Call the Whisper API across SpeechRecognition versions.

        Older releases exposed ``recognize_whisper_api``; 3.17+ renamed it to
        ``recognize_openai`` (the old name raised AttributeError silently).
        """
        if self.api_key:
            os.environ.setdefault("OPENAI_API_KEY", self.api_key)
        language = self.language.split("-")[0]
        legacy = getattr(recognizer, "recognize_whisper_api", None)
        if callable(legacy):
            try:
                return legacy(audio_data, api_key=self.api_key, language=language)
            except TypeError:
                return legacy(audio_data, api_key=self.api_key)
        current = getattr(recognizer, "recognize_openai", None)
        if callable(current):
            return current(audio_data, model="whisper-1", language=language)
        raise RuntimeError(
            "This SpeechRecognition version has no Whisper API recognizer; "
            "use AI_PHONE_STT_BACKEND=google or upgrade SpeechRecognition."
        )
