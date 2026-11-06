#!/usr/bin/env python3
"""Print every audio device PortAudio can see."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ai_phone import audio


def main() -> int:
    try:
        print(audio.format_devices())
    except audio.AudioError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(
        "\nUse the index of the headset input as AI_PHONE_INPUT_DEVICE\n"
        "and the index of the headset output as AI_PHONE_OUTPUT_DEVICE."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
