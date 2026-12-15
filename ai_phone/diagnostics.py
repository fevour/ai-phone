"""Structured setup checks shared by ``main.py --check`` and the web API."""

from __future__ import annotations

import shutil
import sys
from dataclasses import asdict, dataclass

from . import audio
from .config import Settings
from .llm import describe_llm


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    detail: str = ""

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


REQUIRED_MODULES = [
    ("numpy", "numpy"),
    ("sounddevice", "sounddevice"),
    ("soundfile", "soundfile"),
    ("gtts", "gTTS"),
    ("openai", "openai"),
    ("speech_recognition", "SpeechRecognition"),
    ("dotenv", "python-dotenv"),
]


def run_checks(settings: Settings) -> list[Check]:
    """Return one :class:`Check` per dependency or capability."""
    checks: list[Check] = []

    version = sys.version.split()[0]
    checks.append(Check("Python", sys.version_info >= (3, 9), version))

    for module, package in REQUIRED_MODULES:
        try:
            __import__(module)
            checks.append(Check(package, True, "OK"))
        except Exception as exc:  # noqa: BLE001 - report any import failure
            checks.append(Check(package, False, f"MISSING ({exc})"))

    for executable in ("ffmpeg", "ffprobe"):
        path = shutil.which(executable)
        checks.append(Check(executable, bool(path), path if path else "NOT FOUND on PATH"))

    llm = describe_llm(settings)
    if llm["available"]:
        note = " (local, no key)" if llm["provider"] == "ollama" else ""
        checks.append(Check("AI model", True, f"{llm['active_model']} via {llm['provider']}{note}"))
    else:
        checks.append(
            Check(
                "AI model",
                False,
                str(llm["error"] or "No local model found. Start Ollama and pull a model."),
            )
        )

    try:
        devices = audio.query_devices()
        default_in, default_out = audio.default_devices()
        inputs = [device for device in devices if device.is_input]
        outputs = [device for device in devices if device.is_output]
        issues: list[str] = []
        if not inputs:
            issues.append("No microphone found")
        if not outputs:
            issues.append("No speaker found")
        detail_parts = [f"{len(inputs)} input(s), {len(outputs)} output(s)"]
        for device in devices:
            if device.index == default_in:
                detail_parts.append(f"default mic [{device.index}] {device.name}")
            if device.index == default_out:
                detail_parts.append(f"default speaker [{device.index}] {device.name}")
        detail = "; ".join(detail_parts)
        if issues:
            detail = f"{'; '.join(issues)} ({detail})"
        checks.append(Check("Audio devices", not issues, detail))
    except Exception as exc:  # noqa: BLE001 - PortAudio failure is user-facing
        checks.append(Check("Audio devices", False, f"ERROR ({exc})"))

    return checks
