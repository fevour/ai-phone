#!/usr/bin/env python3
"""Play one sentence at several slow-down factors and help pick a favourite.

    python tools/calibrate_speed.py
    python tools/calibrate_speed.py --mode pitch --factors 0.5,0.4,0.3
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ai_phone import audio
from ai_phone.config import Settings
from ai_phone.tts import Speaker

SENTENCE = (
    "Your appointment is at ten fifteen. "
    "Please bring your medication list and your insurance card."
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--factors",
        default="0.60,0.50,0.45,0.40,0.35,0.30",
        help="comma-separated speed factors to try",
    )
    parser.add_argument("--mode", choices=["tempo", "pitch", "native"], help="override TTS mode")
    parser.add_argument("--text", default=SENTENCE, help="sentence to read")
    args = parser.parse_args()

    settings = Settings.from_env()
    mode = args.mode or settings.tts_mode
    factors = [float(part) for part in args.factors.split(",") if part.strip()]

    speaker = Speaker(settings)
    chosen: float | None = None
    try:
        print(f"Rendering {len(factors)} versions in '{mode}' mode...")
        renders = []
        for factor in factors:
            wav = speaker.render(args.text, speed=factor, mode=mode)
            renders.append((factor, wav))

        print("\nFor each version: Enter plays it, s skips, q stops.\n")
        for factor, wav in renders:
            try:
                answer = input(f"{factor:.2f}x  [Enter] play  [s]kip  [q]uit > ")
            except (EOFError, KeyboardInterrupt):
                print()
                break
            answer = answer.strip().lower()
            if answer == "q":
                break
            if answer == "s":
                continue

            audio.play(wav, device=settings.output_device)
            try:
                keep = input("  Use this speed? [y/N] > ").strip().lower()
            except (EOFError, KeyboardInterrupt):
                print()
                break
            if keep.startswith("y"):
                chosen = factor
                break
    except audio.AudioError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    finally:
        speaker.close()

    if chosen is None:
        print("No speed selected.")
        return 0

    print(
        f"\nSelected {chosen:.2f}x.\n\nAdd this to .env:\n\n"
        f"  AI_PHONE_SPEED={chosen:.2f}\n"
        f"  AI_PHONE_TTS_MODE={mode}\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
