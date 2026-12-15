"""Configuration loaded from ``.env`` and environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

DEFAULT_SYSTEM_PROMPT = (
    "You are a calm, patient voice assistant speaking through a Bluetooth headset "
    "to someone who needs extra time to process speech. "
    "Reply in at most two short sentences and under twenty words total. "
    "Use plain spoken English, common words, and short clauses. "
    "Never use markdown, bullet points, emoji, code, or long numbers. "
    "If the question is unclear, ask one short clarifying question."
)

TTS_MODES = {"tempo", "pitch", "native"}
STT_BACKENDS = {"google", "whisper", "whisper_api"}

# Normal TTS speaks roughly this many words per second before time-stretching.
WORDS_PER_SECOND = 2.5


def effective_max_words(max_words: int, speed: float, max_seconds: float = 0.0) -> int:
    """Cap answer length so slow playback stays inside a spoken-time budget.

    At 1.0x a 20-word answer is ~8 seconds; at 0.2x it is ~40 seconds. When
    ``max_seconds`` is positive, only allow as many words as fit in that time.
    """
    if max_words <= 0:
        return 0
    if max_seconds <= 0:
        return max_words
    affordable = int(max_seconds * WORDS_PER_SECOND * max(0.05, float(speed)))
    return max(4, min(int(max_words), affordable))


def _load_dotenv() -> None:
    """Load ``.env`` from the current directory if python-dotenv is installed."""
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(Path.cwd() / ".env")


def _env(*names: str) -> str | None:
    for name in names:
        value = os.environ.get(name)
        if value is not None and value.strip():
            return value.strip()
    return None


def _env_float(name: str, default: float) -> float:
    raw = _env(name)
    if raw is None:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _env_int(name: str) -> int | None:
    raw = _env(name)
    if raw is None:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def _env_bool(name: str, default: bool = False) -> bool:
    raw = _env(name)
    if raw is None:
        return default
    return raw.lower() in {"1", "true", "yes", "on"}


@dataclass
class Settings:
    """Runtime settings. Build one with :meth:`Settings.from_env`."""

    api_key: str | None = None
    base_url: str | None = None
    model: str = "auto"
    system_prompt: str = DEFAULT_SYSTEM_PROMPT

    # Speech output
    tts_lang: str = "en"
    speed: float = 1.0
    # "tempo" keeps pitch, "pitch" draws the voice down, "native" uses gTTS slow=True
    tts_mode: str = "tempo"

    # Speech input
    stt_lang: str = "en-US"
    stt_backend: str = "google"  # google | whisper | whisper_api
    input_device: int | None = None
    output_device: int | None = None
    sample_rate: int = 16000
    listen_timeout: float = 12.0
    phrase_limit: float = 15.0
    silence_ms: int = 900

    # Assistant behaviour
    max_words: int = 20
    max_seconds: float = 30.0  # spoken duration budget at the chosen speed (0 = off)
    history_turns: int = 4
    history_words: int = 120
    cache_enabled: bool = True
    cache_dir: str | None = None
    hotkey: str = "play/pause media"
    keep_audio: bool = False

    def __post_init__(self) -> None:
        self.speed = max(0.2, min(4.0, float(self.speed)))
        if self.tts_mode not in TTS_MODES:
            self.tts_mode = "tempo"
        self.sample_rate = int(self.sample_rate)
        self.listen_timeout = max(1.0, float(self.listen_timeout))
        self.phrase_limit = max(1.0, float(self.phrase_limit))
        self.silence_ms = max(200, int(self.silence_ms))
        self.max_words = max(3, int(self.max_words))
        self.max_seconds = max(0.0, float(self.max_seconds))
        self.history_turns = max(0, int(self.history_turns))
        self.history_words = max(0, int(self.history_words))
        if self.stt_backend not in STT_BACKENDS:
            self.stt_backend = "google"
        if not self.tts_lang:
            self.tts_lang = "en"
        if not self.stt_lang:
            self.stt_lang = self.tts_lang
        if self.cache_dir is not None:
            self.cache_dir = str(self.cache_dir).strip() or None

    @property
    def has_llm_credentials(self) -> bool:
        return bool(self.api_key or self.base_url)

    @property
    def effective_max_words(self) -> int:
        """Answer word cap honouring both ``max_words`` and the spoken-time budget."""
        return effective_max_words(self.max_words, self.speed, self.max_seconds)

    @classmethod
    def from_env(cls) -> Settings:
        _load_dotenv()

        lang = _env("AI_PHONE_LANG") or "en"
        stt_lang = _env("AI_PHONE_STT_LANG")
        if stt_lang is None:
            stt_lang = lang if "-" in lang else f"{lang}-US"

        return cls(
            api_key=_env("OPENAI_API_KEY", "AI_PHONE_API_KEY"),
            base_url=_env("OPENAI_BASE_URL", "AI_PHONE_BASE_URL"),
            model=_env("AI_PHONE_MODEL") or "auto",
            system_prompt=_env("AI_PHONE_SYSTEM_PROMPT") or DEFAULT_SYSTEM_PROMPT,
            tts_lang=lang.split("-")[0],
            speed=_env_float("AI_PHONE_SPEED", 1.0),
            tts_mode=(_env("AI_PHONE_TTS_MODE") or "tempo").lower(),
            stt_lang=stt_lang,
            stt_backend=(_env("AI_PHONE_STT_BACKEND") or "google").lower(),
            input_device=_env_int("AI_PHONE_INPUT_DEVICE"),
            output_device=_env_int("AI_PHONE_OUTPUT_DEVICE"),
            sample_rate=int(_env_float("AI_PHONE_SAMPLE_RATE", 16000)),
            listen_timeout=_env_float("AI_PHONE_LISTEN_TIMEOUT", 12.0),
            phrase_limit=_env_float("AI_PHONE_PHRASE_LIMIT", 15.0),
            silence_ms=int(_env_float("AI_PHONE_SILENCE_MS", 900)),
            max_words=int(_env_float("AI_PHONE_MAX_WORDS", 20)),
            max_seconds=_env_float("AI_PHONE_MAX_SECONDS", 30.0),
            history_turns=int(_env_float("AI_PHONE_HISTORY_TURNS", 4)),
            history_words=int(_env_float("AI_PHONE_HISTORY_WORDS", 120)),
            cache_enabled=_env_bool("AI_PHONE_TTS_CACHE", True),
            cache_dir=_env("AI_PHONE_CACHE_DIR"),
            hotkey=_env("AI_PHONE_HOTKEY") or "play/pause media",
            keep_audio=_env_bool("AI_PHONE_KEEP_AUDIO"),
        )
