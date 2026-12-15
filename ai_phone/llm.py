"""LLM step: local-first chat (Ollama), short spoken answers, memory replay.

By default TalkMe talks to a local Ollama server (no API keys). If a remote
OpenAI-compatible provider is configured via ``base_url``/``api_key`` it uses
that instead. Reasoning models that support Ollama's ``think`` flag are asked
not to think out loud, which keeps short spoken replies fast and clean.
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

from .config import Settings
from .memory import Conversation

_MARKDOWN = re.compile(r"[*_`#>\[\]]+")
_PREFIX = re.compile(r"^\s*(?:ai|assistant|answer|talkme)\s*:\s*", re.IGNORECASE)
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")
_MD_LINK = re.compile(r"\[([^\]]+)\]\((?:https?://|www\.)[^)]+\)")
_URL = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
_EMOJI = re.compile("[\U0001f000-\U0001faff\u2600-\u27bf\ufe0f\u200d\u2190-\u21ff\u2b00-\u2bff]+")

# Spoken rewrites: symbols and abbreviations TTS either skips or reads oddly.
_SPEECH_FIXES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\be\.g\.,?\s*", re.IGNORECASE), "for example "),
    (re.compile(r"\bi\.e\.,?\s*", re.IGNORECASE), "that is "),
    (re.compile(r"\betc\.", re.IGNORECASE), "and so on"),
    (re.compile(r"\bapprox\.", re.IGNORECASE), "about"),
    (re.compile(r"\bvs\.?", re.IGNORECASE), "versus"),
    (re.compile(r"\bDr\.\s*"), "Doctor "),
    (re.compile(r"\bMr\.\s*"), "Mister "),
    (re.compile(r"\bMrs\.\s*"), "Missus "),
    (re.compile(r"\$(\d[\d,]*(?:\.\d+)?)"), r"\1 dollars"),
    (re.compile(r"(\d+(?:\.\d+)?)\s*%"), r"\1 percent"),
    (re.compile(r"\s*&\s*"), " and "),
    (re.compile(r"\s+w/\s*"), " with "),
    (re.compile(r"\s+w/o\s*"), " without "),
]

DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_OPENAI_MODEL = "gpt-4o-mini"
AUTO_MODEL = "auto"


class LLMUnavailableError(RuntimeError):
    """No local model is reachable and no remote provider is configured."""


# ------------------------------------------------------------- speech cleanup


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
    """Strip markup and expand symbols/abbreviations for pleasant TTS.

    ``max_words=0`` disables the word cap (useful for short voice previews).
    """
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    # Drop list markers before newlines become spaces.
    text = re.sub(r"(?m)^\s*(?:[-+\u2022]|\d+[.)])\s+", "", text)
    text = text.replace("\n", " ")
    # Markdown links keep their label; bare URLs are dropped entirely.
    text = _MD_LINK.sub(r"\1", text)
    text = _URL.sub("", text)
    text = _MARKDOWN.sub("", text)
    text = _EMOJI.sub("", text)
    text = _PREFIX.sub("", text)
    text = re.sub(r"\s+", " ", text).strip()
    text = text.replace("\u2026", "...").replace("\u2014", ",").replace("\u2013", ",")
    for pattern, replacement in _SPEECH_FIXES:
        text = pattern.sub(replacement, text)
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    if max_words:
        text = _limit_words(text, max_words)
    return text.strip()


# --------------------------------------------------------------- local models


def _normalize_ollama_root(value: str | None) -> str:
    """Turn ``127.0.0.1:11434`` or ``http://x:11434/v1`` into the Ollama root."""
    raw = (value or "").strip() or DEFAULT_OLLAMA_URL
    if not raw.startswith(("http://", "https://")):
        raw = "http://" + raw
    parsed = urllib.parse.urlparse(raw)
    path = parsed.path.rstrip("/")
    for suffix in ("/v1", "/api"):
        if path.endswith(suffix):
            path = path[: -len(suffix)]
    netloc = parsed.netloc or parsed.path
    return f"{parsed.scheme}://{netloc}{path.rstrip('/')}"


def _http_json(
    url: str,
    payload: dict | None = None,
    *,
    timeout: float = 1.5,
    api_key: str | None = None,
) -> dict:
    headers = {"Accept": "application/json"}
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    request = urllib.request.Request(
        url, data=data, headers=headers, method="POST" if payload is not None else "GET"
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", errors="replace")[:300]
        except Exception:  # noqa: BLE001
            pass
        raise RuntimeError(f"HTTP {exc.code}: {detail or exc.reason}") from exc
    except urllib.error.URLError as exc:
        raise ConnectionError(str(exc.reason)) from exc
    except OSError as exc:
        raise ConnectionError(str(exc)) from exc
    try:
        return json.loads(body) if body else {}
    except ValueError as exc:
        raise RuntimeError("unexpected non-JSON response") from exc


@dataclass
class OllamaModel:
    name: str
    size: int = 0
    parameter_size: str = ""


def list_ollama_models(root: str, timeout: float = 1.5) -> list[OllamaModel]:
    """Return the models installed in a local Ollama server."""
    data = _http_json(f"{root.rstrip('/')}/api/tags", timeout=timeout)
    models: list[OllamaModel] = []
    for item in data.get("models", []) or []:
        name = str(item.get("name") or item.get("model") or "").strip()
        if not name:
            continue
        details = item.get("details") or {}
        models.append(
            OllamaModel(
                name=name,
                size=int(item.get("size") or 0),
                parameter_size=str(details.get("parameter_size") or ""),
            )
        )
    return models


def _model_score(model: OllamaModel) -> float:
    """Lower is better: prefer fast chat models, avoid vision/coder models."""
    name = model.name.lower()
    score = 0.0
    if any(bad in name for bad in ("moondream", "llava", "vision", "coder", "embed")):
        score += 100.0
    if name == "qwen3.5:4b":
        score -= 50.0
    elif "qwen3.5" in name:
        score -= 40.0
    elif "qwen3" in name or "qwen2.5" in name:
        score -= 35.0
    elif "gemma" in name:
        score -= 30.0
    elif "gpt-oss" in name:
        score -= 20.0
    elif any(token in name for token in ("llama", "mistral", "phi", "deepseek", "granite")):
        score -= 10.0
    # Prefer lighter models when scores tie: short spoken answers stay snappy.
    size_gb = model.size / 1e9 if model.size else 0.0
    if 0 < size_gb <= 12:
        score += size_gb * 0.4
    elif size_gb > 12:
        score += 12.0 + size_gb * 0.5
    return score


def pick_model(models: list[OllamaModel], preferred: str = AUTO_MODEL) -> str:
    """Choose the requested model or the best available one when ``auto``."""
    if not models:
        raise LLMUnavailableError(
            "Ollama is running but has no models installed. "
            "Pull one first, for example: ollama pull qwen3.5:4b"
        )
    preferred = (preferred or AUTO_MODEL).strip()
    names = [model.name for model in models]
    if preferred and preferred.lower() != AUTO_MODEL:
        if preferred in names:
            return preferred
        matches = [name for name in names if name.split(":")[0] == preferred]
        if matches:
            return matches[0]
        raise LLMUnavailableError(
            f"Model '{preferred}' is not installed in Ollama. Available models: {', '.join(names)}"
        )
    best = min(models, key=lambda model: (_model_score(model), model.name))
    return best.name


@dataclass
class LLMConnection:
    provider: str  # "ollama" | "openai"
    model: str
    root_url: str = ""
    base_url: str = ""
    api_key: str = ""
    models: list[str] = field(default_factory=list)


def _list_openai_models(base_url: str, api_key: str, timeout: float = 1.0) -> list[str]:
    try:
        data = _http_json(
            f"{base_url.rstrip('/')}/models", timeout=timeout, api_key=api_key or None
        )
    except Exception:  # noqa: BLE001 - discovery is best-effort
        return []
    names: list[str] = []
    for item in data.get("data", []) or []:
        model_id = str(item.get("id") or "").strip()
        if model_id:
            names.append(model_id)
    return names


def resolve_connection(settings: Settings, *, timeout: float = 1.5) -> LLMConnection:
    """Decide which model provider to use. Local Ollama is the default."""
    preferred = (settings.model or AUTO_MODEL).strip()
    explicit_base = (settings.base_url or "").strip()
    api_key = (settings.api_key or "").strip()

    if explicit_base:
        parsed = urllib.parse.urlparse(
            explicit_base if "://" in explicit_base else "http://" + explicit_base
        )
        is_local_ollama = parsed.hostname in {"127.0.0.1", "localhost", "::1"} and (
            parsed.port == 11434
        )
        if is_local_ollama:
            root = _normalize_ollama_root(explicit_base)
            try:
                models = list_ollama_models(root, timeout=timeout)
            except Exception as exc:  # noqa: BLE001
                raise LLMUnavailableError(f"Could not reach Ollama at {root}: {exc}") from exc
            chosen = pick_model(models, preferred)
            return LLMConnection(
                provider="ollama",
                model=chosen,
                root_url=root,
                models=[model.name for model in models],
            )
        model = preferred if preferred.lower() != AUTO_MODEL else DEFAULT_OPENAI_MODEL
        if model == DEFAULT_OPENAI_MODEL and preferred.lower() == AUTO_MODEL:
            discovered = _list_openai_models(explicit_base, api_key, timeout=timeout)
            if discovered:
                model = discovered[0]
        return LLMConnection(
            provider="openai",
            model=model,
            base_url=explicit_base,
            api_key=api_key or "local",
        )

    # A real API key means the user explicitly chose a remote provider.
    if api_key and api_key.lower() not in {"ollama", "local"}:
        model = preferred if preferred.lower() != AUTO_MODEL else DEFAULT_OPENAI_MODEL
        return LLMConnection(provider="openai", model=model, api_key=api_key)

    # Default: local Ollama, no key needed.
    root = _normalize_ollama_root(os.environ.get("OLLAMA_HOST"))
    try:
        models = list_ollama_models(root, timeout=timeout)
    except Exception as exc:  # noqa: BLE001
        raise LLMUnavailableError(
            f"No local AI model found at {root}. Start Ollama (ollama serve) and "
            f"pull a model (for example: ollama pull qwen3.5:4b). ({exc})"
        ) from exc
    chosen = pick_model(models, preferred)
    return LLMConnection(
        provider="ollama",
        model=chosen,
        root_url=root,
        models=[model.name for model in models],
    )


def describe_llm(settings: Settings, *, timeout: float = 1.0) -> dict[str, object]:
    """Non-throwing status summary used by the web UI and startup banner."""
    try:
        connection = resolve_connection(settings, timeout=timeout)
    except Exception as exc:  # noqa: BLE001
        return {
            "available": False,
            "provider": "none",
            "active_model": None,
            "requested_model": settings.model,
            "models": [],
            "base_url": settings.base_url or _normalize_ollama_root(os.environ.get("OLLAMA_HOST")),
            "error": str(exc),
        }
    return {
        "available": True,
        "provider": connection.provider,
        "active_model": connection.model,
        "requested_model": settings.model,
        "models": connection.models,
        "base_url": connection.base_url or connection.root_url,
        "error": None,
    }


# ---------------------------------------------------------------------- brain


class Brain:
    """Local Ollama or OpenAI-compatible chat client with speech cleanup."""

    def __init__(
        self,
        settings: Settings,
        conversation: Conversation | None = None,
    ) -> None:
        self.settings = settings
        self.connection = resolve_connection(settings)
        self.provider = self.connection.provider
        self.model = self.connection.model
        self.client = None
        if self.provider == "openai":
            try:
                from openai import OpenAI
            except ImportError as exc:
                raise RuntimeError(
                    "The openai package is missing. Install it with: pip install openai"
                ) from exc
            client_kwargs = {"api_key": self.connection.api_key or "local"}
            if self.connection.base_url:
                client_kwargs["base_url"] = self.connection.base_url
            self.client = OpenAI(**client_kwargs)
        self._use_think_param = True

        if conversation is not None:
            self.conversation: Conversation | None = conversation
        elif settings.history_turns > 0:
            self.conversation = Conversation(settings.history_turns, settings.history_words)
        else:
            self.conversation = None

    @property
    def history(self) -> list[dict[str, str]]:
        return self.conversation.snapshot() if self.conversation else []

    def reset(self) -> None:
        if self.conversation is not None:
            self.conversation.clear()

    def reply(self, prompt: str) -> str:
        budget = self.settings.effective_max_words
        messages: list[dict[str, str]] = [
            {"role": "system", "content": self.settings.system_prompt}
        ]
        if self.conversation is not None:
            messages.extend(self.conversation.messages(prompt))
        else:
            messages.append({"role": "user", "content": prompt})
        max_tokens = max(60, min(300, budget * 6))

        last_error: Exception | None = None
        for attempt in range(2):
            try:
                if self.provider == "ollama":
                    answer = self._ollama_reply(messages, max_tokens)
                else:
                    response = self.client.chat.completions.create(
                        model=self.model,
                        messages=messages,
                        temperature=0.4,
                        max_tokens=max_tokens,
                    )
                    answer = (response.choices[0].message.content or "").strip()
                if not answer:
                    last_error = RuntimeError("the model returned an empty answer")
                    continue
                cleaned = clean_for_speech(answer, budget)
                if not cleaned:
                    last_error = RuntimeError("the model returned unusable text")
                    continue
                if self.conversation is not None:
                    self.conversation.add(prompt, cleaned)
                return cleaned
            except Exception as exc:  # network, auth, rate limit...
                last_error = exc
                if attempt == 0:
                    time.sleep(1.0)

        raise RuntimeError(f"LLM request failed: {last_error}")

    def _ollama_reply(self, messages: list[dict[str, str]], max_tokens: int) -> str:
        payload: dict[str, object] = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "keep_alive": os.environ.get("TALKME_KEEP_ALIVE", "5m"),
            "options": {"temperature": 0.4, "num_predict": max(32, int(max_tokens))},
        }
        if self._use_think_param:
            payload["think"] = False
        url = f"{self.connection.root_url.rstrip('/')}/api/chat"
        timeout = float(os.environ.get("TALKME_LLM_TIMEOUT", "90"))
        try:
            data = _http_json(url, payload, timeout=timeout)
        except RuntimeError as exc:
            # Older Ollama builds or non-thinking models may reject `think`.
            if self._use_think_param and "think" in str(exc).lower():
                self._use_think_param = False
                payload.pop("think", None)
                data = _http_json(url, payload, timeout=timeout)
            else:
                raise
        message = data.get("message") or {}
        content = str(message.get("content") or "").strip()
        if not content:
            thinking = str(message.get("thinking") or "").strip()
            if thinking:
                raise RuntimeError(
                    "the model only produced reasoning; try a smaller/non-thinking model"
                )
        return content
