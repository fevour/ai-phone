"""LLM step: keep answers short enough to be bearable at 0.45x speed."""

from __future__ import annotations

import re
import time

from .config import Settings

_MARKDOWN = re.compile(r"[*_`#>\[\]]+")
_PREFIX = re.compile(r"^\s*(?:ai|assistant|answer)\s*:\s*", re.IGNORECASE)
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")


def _limit_words(text: str, max_words: int) -> str:
    """Keep whole sentences while they fit, then clip the last one to budget."""
    sentences = [part for part in _SENTENCE_SPLIT.split(text) if part.strip()]
    kept: list[str] = []
    count = 0

    for sentence in sentences:
        remaining = max_words - count
        if remaining <= 0:
            break

        words = sentence.split()
        if len(words) <= remaining:
            kept.append(" ".join(words))
            count += len(words)
            continue

        # A sentence overflows the budget: keep the first `remaining` words so
        # the answer still carries information instead of being dropped whole.
        clipped = " ".join(words[:remaining]).rstrip(",;:- ")
        if clipped:
            if clipped[-1] not in ".!?":
                clipped += "."
            kept.append(clipped)
        break

    return " ".join(kept) if kept else text


def clean_for_speech(text: str, max_words: int = 20) -> str:
    """Strip things a TTS engine reads out loud but a listener cannot see."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    # Drop list markers before newlines become spaces.
    text = re.sub(r"(?m)^\s*(?:[-+\u2022]|\d+[.)])\s+", "", text)
    text = text.replace("\n", " ")
    text = _MARKDOWN.sub("", text)
    text = _PREFIX.sub("", text)
    text = re.sub(r"\s+", " ", text).strip()
    text = text.replace("\u2026", "...").replace("\u2014", ",").replace("\u2013", ",")
    if max_words:
        text = _limit_words(text, max_words)
    return text.strip()


class Brain:
    """OpenAI-compatible chat client (works with OpenAI, Ollama, LM Studio...)."""

    def __init__(self, settings: Settings) -> None:
        if not settings.has_llm_credentials:
            raise RuntimeError(
                "No LLM credentials found. Put OPENAI_API_KEY in .env "
                "(or OPENAI_BASE_URL for a local server)."
            )
        try:
            from openai import OpenAI
        except ImportError as exc:
            raise RuntimeError(
                "The openai package is missing. Install it with: pip install openai"
            ) from exc

        client_kwargs = {"api_key": settings.api_key or "local"}
        if settings.base_url:
            client_kwargs["base_url"] = settings.base_url
        self.client = OpenAI(**client_kwargs)
        self.settings = settings

    def reply(self, prompt: str) -> str:
        last_error: Exception | None = None

        for attempt in range(2):
            try:
                response = self.client.chat.completions.create(
                    model=self.settings.model,
                    messages=[
                        {"role": "system", "content": self.settings.system_prompt},
                        {"role": "user", "content": prompt},
                    ],
                    temperature=0.4,
                    max_tokens=150,
                )
                answer = (response.choices[0].message.content or "").strip()
                if answer:
                    return clean_for_speech(answer, self.settings.max_words)
                last_error = RuntimeError("the model returned an empty answer")
            except Exception as exc:  # network, auth, rate limit...
                last_error = exc
                if attempt == 0:
                    time.sleep(1.0)

        raise RuntimeError(f"LLM request failed: {last_error}")
