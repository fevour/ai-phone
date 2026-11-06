"""Microphone capture with voice-activity detection, plus transcription.

Capture uses sounddevice rather than PyAudio: it ships PortAudio wheels, lets us
select the Bluetooth headset by index, and avoids the PyAudio build problems on
newer Python versions.
"""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass

import numpy as np

from .audio import AudioError, sounddevice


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
        try:
            import speech_recognition as sr
        except ImportError as exc:
            raise AudioError(
                "SpeechRecognition is missing. Install it with: pip install SpeechRecognition"
            ) from exc

        recognizer = sr.Recognizer()
        audio_data = sr.AudioData(result.audio.tobytes(), result.sample_rate, 2)

        try:
            if self.backend == "whisper":
                text = recognizer.recognize_whisper(
                    audio_data, language=self.language.split("-")[0]
                )
            elif self.backend == "whisper_api":
                text = recognizer.recognize_whisper_api(
                    audio_data, api_key=self.api_key
                )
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
