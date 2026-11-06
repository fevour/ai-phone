"""Audio device discovery and playback helpers built on PortAudio/sounddevice."""

from __future__ import annotations

import shutil
import subprocess
import wave
from dataclasses import dataclass
from pathlib import Path


class AudioError(RuntimeError):
    """Raised when the audio stack cannot list, capture, or play audio."""


@dataclass(frozen=True)
class Device:
    index: int
    name: str
    hostapi: str
    inputs: int
    outputs: int
    default_samplerate: float

    @property
    def is_input(self) -> bool:
        return self.inputs > 0

    @property
    def is_output(self) -> bool:
        return self.outputs > 0


def sounddevice():
    """Import sounddevice lazily so ``--help`` works without audio drivers."""
    try:
        import sounddevice as sd
    except Exception as exc:  # OSError when PortAudio is missing
        raise AudioError(
            "sounddevice is not available. Install it with: pip install sounddevice"
        ) from exc
    return sd


def query_devices() -> list[Device]:
    """Return every device PortAudio can see, with its backend name."""
    sd = sounddevice()
    try:
        raw = sd.query_devices()
        hostapis = sd.query_hostapis()
    except Exception as exc:
        raise AudioError(f"PortAudio could not enumerate devices: {exc}") from exc

    devices: list[Device] = []
    for index, info in enumerate(raw):
        api_index = info["hostapi"]
        host = hostapis[api_index]["name"] if api_index < len(hostapis) else "?"
        devices.append(
            Device(
                index=index,
                name=str(info["name"]),
                hostapi=str(host),
                inputs=int(info["max_input_channels"]),
                outputs=int(info["max_output_channels"]),
                default_samplerate=float(info["default_samplerate"]),
            )
        )
    return devices


def default_devices() -> tuple[int | None, int | None]:
    """Return ``(default_input, default_output)`` indexes if available."""
    try:
        sd = sounddevice()
        pair = sd.default.device
        return (pair[0], pair[1])
    except Exception:
        return (None, None)


def format_devices() -> str:
    """Human-readable device table used by ``--list-devices``."""
    devices = query_devices()
    default_in, default_out = default_devices()
    lines = [
        f"{'idx':>4}  {'in':>2}  {'out':>3}  {'backend':<20} device",
        f"{'-' * 4}  {'-' * 2}  {'-' * 3}  {'-' * 20} {'-' * 40}",
    ]
    for device in devices:
        marks = ""
        if device.index == default_in:
            marks += "  [default input]"
        if device.index == default_out:
            marks += "  [default output]"
        lines.append(
            f"{device.index:>4}  {device.inputs:>2}  {device.outputs:>3}  "
            f"{device.hostapi[:20]:<20} {device.name}{marks}"
        )
    return "\n".join(lines)


def resolve_device(spec: str | None, kind: str) -> int | None:
    """Turn ``"3"`` or ``"Headset"`` into a PortAudio device index."""
    if spec is None or not str(spec).strip():
        return None
    text = str(spec).strip()
    if text.lstrip("-").isdigit():
        return int(text)

    needle = text.lower()
    for device in query_devices():
        available = device.inputs if kind == "input" else device.outputs
        if available and needle in device.name.lower():
            return device.index
    raise AudioError(
        f"No {kind} device matching {text!r}. Run: python main.py --list-devices"
    )


def play(path: Path | str, device: int | None = None) -> None:
    """Play an audio file, preferring sounddevice so we can target a headset."""
    path = Path(path)
    if not path.exists():
        raise AudioError(f"Audio file not found: {path}")

    try:
        _play_sounddevice(path, device)
        return
    except Exception as first_error:
        try:
            _play_ffplay(path)
        except Exception as second_error:
            raise AudioError(
                f"Playback failed ({first_error}); ffplay fallback failed ({second_error})"
            ) from second_error


def _play_sounddevice(path: Path, device: int | None) -> None:
    import soundfile as sf

    data, samplerate = sf.read(str(path), dtype="float32", always_2d=True)
    sd = sounddevice()
    sd.play(data, samplerate, device=device)
    sd.wait()


def _play_ffplay(path: Path) -> None:
    exe = shutil.which("ffplay")
    if exe is None:
        raise AudioError("ffplay is not on PATH")
    subprocess.run(
        [exe, "-nodisp", "-autoexit", "-loglevel", "quiet", str(path)],
        check=False,
    )


def ffmpeg_path() -> str:
    exe = shutil.which("ffmpeg")
    if exe is None:
        raise AudioError(
            "ffmpeg is not on PATH. Install it (winget install Gyan.FFmpeg) and reopen the terminal."
        )
    return exe


def ffprobe_path() -> str | None:
    return shutil.which("ffprobe")


def wav_seconds(path: Path | str) -> float:
    with wave.open(str(path), "rb") as handle:
        frames = handle.getnframes()
        rate = handle.getframerate() or 1
        return frames / float(rate)
