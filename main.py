#!/usr/bin/env python3
"""TalkMe - an ultra-slow voice assistant for Bluetooth headsets.

Typical use:
    python main.py                 interactive: Enter to talk, q to quit
    python main.py --once          one question, then exit (map this to a button)
    python main.py --web           browser studio backed by your local AI model
    python main.py --text "..."    test the slow-TTS pipeline without the mic
    python main.py --list-devices  find headset indexes for .env
    python main.py --check         verify dependencies, ffmpeg, mic, local model
"""

from __future__ import annotations

import argparse
import queue
import shutil
import sys
from dataclasses import replace
from pathlib import Path

from ai_phone import __version__, audio, diagnostics
from ai_phone.config import Settings
from ai_phone.llm import Brain
from ai_phone.stt import Listener, Transcriber
from ai_phone.tts import Speaker

BANNER = "TalkMe - slow, clear voice assistant"


class Assistant:
    """One microphone -> STT -> LLM -> slow TTS round trip."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.listener = Listener(
            sample_rate=settings.sample_rate,
            device=settings.input_device,
            silence_ms=settings.silence_ms,
            listen_timeout=settings.listen_timeout,
            phrase_limit=settings.phrase_limit,
        )
        self.transcriber = Transcriber(
            language=settings.stt_lang,
            backend=settings.stt_backend,
            api_key=settings.api_key,
        )
        self.speaker = Speaker(settings)
        self._brain: Brain | None = None

    @property
    def brain(self) -> Brain:
        if self._brain is None:
            self._brain = Brain(self.settings)
        return self._brain

    def ask_once(self) -> bool:
        """Capture, understand, answer, and speak. Returns True on success."""
        try:
            captured = self.listener.listen("Listening")
            if captured is None:
                return False

            question = self.transcriber.transcribe(captured)
            if not question:
                self.speaker.speak("Sorry, I did not catch that.")
                return False

            print(f"You: {question}")
            try:
                answer = self.brain.reply(question)
            except Exception as exc:
                print(f"[llm] {exc}", file=sys.stderr)
                return False

            print(f"TalkMe: {answer}")
            self.speaker.speak(answer)
            return True
        except KeyboardInterrupt:
            print("\n[main] interrupted")
            return False
        except audio.AudioError as exc:
            print(f"[audio] {exc}", file=sys.stderr)
            return False

    def reset_memory(self) -> None:
        if self._brain is not None:
            self._brain.reset()

    def close(self) -> None:
        self.speaker.close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="talkme",
        description=BANNER,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "examples:\n"
            "  python main.py --check\n"
            "  python main.py --list-devices\n"
            '  python main.py --text "The train leaves at four." --speed 1.0\n'
            "  python main.py --once\n"
            "  python main.py --hotkey\n"
        ),
    )
    parser.add_argument("--once", action="store_true", help="one question, then exit")
    parser.add_argument("--text", help="speak this text without using the mic or LLM")
    parser.add_argument("--save", help="with --text, write the slowed WAV here instead of playing")
    parser.add_argument("--speed", type=float, help="speech rate factor, 0.2-4.0 (default 1.0)")
    parser.add_argument(
        "--mode",
        choices=["tempo", "pitch", "native"],
        help="tempo = same pitch, pitch = deeper drawl, native = gTTS slow=True",
    )
    parser.add_argument("--lang", help="language code, e.g. en, es, fr")
    parser.add_argument("--model", help="LLM model name, e.g. gpt-4o-mini")
    parser.add_argument("--mic", help="input device index or name fragment")
    parser.add_argument("--output", help="output device index or name fragment")
    parser.add_argument("--hotkey", action="store_true", help="trigger on the headset media key")
    parser.add_argument(
        "--web", action="store_true", help="launch the local web studio (browser UI + API)"
    )
    parser.add_argument(
        "--port", type=int, default=7860, help="with --web, port to listen on (default 7860)"
    )
    parser.add_argument(
        "--host", default="127.0.0.1", help="with --web, host to bind (default 127.0.0.1)"
    )
    parser.add_argument("--list-devices", action="store_true", help="print audio devices and exit")
    parser.add_argument("--check", action="store_true", help="run a setup self-check and exit")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def apply_overrides(settings: Settings, args: argparse.Namespace) -> Settings:
    changes: dict = {}
    if args.speed is not None:
        changes["speed"] = args.speed
    if args.mode:
        changes["tts_mode"] = args.mode
    if args.lang:
        changes["tts_lang"] = args.lang.split("-")[0]
        changes["stt_lang"] = args.lang
    if args.model:
        changes["model"] = args.model
    if args.mic:
        changes["input_device"] = audio.resolve_device(args.mic, "input")
    if args.output:
        changes["output_device"] = audio.resolve_device(args.output, "output")
    return replace(settings, **changes) if changes else settings


def self_check(settings: Settings) -> int:
    print(f"{BANNER}\n{'-' * 46}")
    failures = 0
    for check in diagnostics.run_checks(settings):
        if not check.ok:
            failures += 1
        print(f"{check.name:<17}: {check.detail}")
    print(f"{'Model setting':<17}: {settings.model}")
    budget = settings.effective_max_words
    print(
        f"{'Speech rate':<17}: {settings.speed:.2f}x ({settings.tts_mode}), "
        f"up to {budget} words ({settings.max_seconds:.0f}s budget)"
    )
    print(f"{'Memory':<17}: {settings.history_turns} turns / {settings.history_words} words")
    print("-" * 46)
    print("Ready." if failures == 0 else f"{failures} issue(s) to fix.")
    return 0 if failures == 0 else 1


def interactive(assistant: Assistant) -> None:
    settings = assistant.settings
    print(f"\n{BANNER}")
    print(
        f"speed {settings.speed:.2f}x ({settings.tts_mode}) | model {settings.model} | "
        f"STT {settings.stt_backend} | memory {settings.history_turns} turns"
    )
    print("Press Enter, wait for 'Listening', then speak. r resets memory, q quits.\n")

    while True:
        try:
            key = input("[Enter] talk   [r] reset memory   [q] quit > ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if key in {"q", "quit", "exit"}:
            break
        if key in {"r", "reset"}:
            assistant.reset_memory()
            print("[memory] cleared")
            continue
        assistant.ask_once()


def hotkey_loop(assistant: Assistant) -> int:
    try:
        import keyboard
    except ImportError:
        print(
            "The optional 'keyboard' package is required for --hotkey:\n  pip install keyboard",
            file=sys.stderr,
        )
        return 2

    events: queue.Queue[str] = queue.Queue()
    hotkey = assistant.settings.hotkey
    try:
        keyboard.add_hotkey(hotkey, lambda: events.put("go"))
    except Exception as exc:
        print(f"Could not register hotkey {hotkey!r}: {exc}", file=sys.stderr)
        return 2

    print(f"{BANNER}\nWaiting for '{hotkey}' (paired headset button). Ctrl+C to stop.")
    try:
        while True:
            events.get()
            assistant.ask_once()
            while not events.empty():  # ignore repeats pressed during the answer
                events.get()
    except KeyboardInterrupt:
        print("\n[main] stopped")
    finally:
        keyboard.remove_all_hotkeys()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.save and not args.text:
        parser.error("--save can only be used together with --text")
    if args.hotkey and args.once:
        parser.error("choose either --hotkey or --once, not both")
    if args.speed is not None and not 0.2 <= args.speed <= 4.0:
        print("warning: --speed is clamped to the 0.2-4.0 range", file=sys.stderr)

    settings = Settings.from_env()

    try:
        settings = apply_overrides(settings, args)
    except audio.AudioError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.list_devices:
        try:
            print(audio.format_devices())
        except audio.AudioError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        print("\nPut an input index in .env as AI_PHONE_INPUT_DEVICE")
        print("and an output index as AI_PHONE_OUTPUT_DEVICE.")
        return 0

    if args.web:
        from web.app import run_server

        return run_server(settings=settings, host=args.host, port=args.port)

    if args.check:
        return self_check(settings)

    if args.text:
        speaker = Speaker(settings)
        try:
            wav = speaker.render(args.text)
            if args.save:
                target = Path(args.save).expanduser()
                if target.suffix.lower() != ".wav":
                    target = target.with_suffix(".wav")
                shutil.copyfile(wav, target)
                print(f"Saved {target}")
            else:
                audio.play(wav, device=settings.output_device)
                print(f"Played {audio.wav_seconds(wav):.1f}s at {settings.speed:.2f}x")
        except Exception as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        finally:
            speaker.close()
        return 0

    assistant = Assistant(settings)
    try:
        if args.hotkey:
            return hotkey_loop(assistant)
        if args.once:
            return 0 if assistant.ask_once() else 1
        interactive(assistant)
        return 0
    finally:
        assistant.close()


if __name__ == "__main__":
    raise SystemExit(main())
