"""AI PHONE - call assistant.

Dial your Twilio number from your iPhone, answer the call on your glasses, and
just talk. Twilio transcribes the question, this server asks OpenAI for a short
answer, and Twilio speaks it back slowly with Amazon Polly SSML.

Endpoints
    GET  /            status JSON (no secrets)
    GET  /health      health check for Render
    POST /voice       first webhook: greeting + listen
    POST /answer      speech result: answer + listen again
    POST /status      optional call status callback

Run locally:  python app.py
Production:   gunicorn app:app --bind 0.0.0.0:$PORT
"""

from __future__ import annotations

import logging
import os
import re
import sys
from dataclasses import dataclass
from xml.sax.saxutils import escape

import requests
from dotenv import load_dotenv
from flask import Flask, Response, jsonify, request

load_dotenv()

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO").upper())
log = logging.getLogger("ai_phone.call")

SYSTEM_PROMPT = (
    "You are a calm, patient voice assistant speaking into someone's smart "
    "glasses over a phone call. They need extra time to process speech. "
    "Reply in at most two short sentences and under twenty words total. "
    "Use plain spoken English, short clauses, and common words. "
    "Never use markdown, bullet points, emoji, code, or long numbers. "
    "If the question is unclear, ask one short clarifying question."
)

# Spoken words that end the call.
GOODBYE = {
    "bye",
    "goodbye",
    "good bye",
    "stop",
    "hang up",
    "hangup",
    "that is all",
    "thats all",
    "that will be all",
    "no thanks",
    "no thank you",
}

# Characters that break XML or read badly through text-to-speech.
_JUNK = re.compile(r"[*_`#>\[\]]+")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


class AssistantError(RuntimeError):
    """The LLM could not produce an answer."""


def _env(name: str, default: str = "") -> str:
    return (os.getenv(name) or default).strip()


def _env_int(name: str, default: int) -> int:
    try:
        return int(_env(name, str(default)))
    except ValueError:
        log.warning("%s is not a number; using %s", name, default)
        return default


def _env_bool(name: str, default: bool = False) -> bool:
    value = _env(name).lower()
    if not value:
        return default
    return value in {"1", "true", "yes", "on"}


@dataclass
class Config:
    """Everything tunable lives here, all overridable from the environment."""

    openai_key: str = ""
    model: str = "gpt-4o-mini"
    voice: str = "Polly.Joanna"          # standard Polly voice: full SSML support
    language: str = "en-US"
    rate: str = "65%"                    # 100% is normal; 50%-80% is slow
    max_words: int = 24
    max_tokens: int = 80
    speech_timeout: str = "3"            # seconds of silence before sending
    input_timeout: str = "10"            # seconds to wait for speech to start
    speech_model: str = ""               # e.g. "phone_call" once tested
    max_turns: int = 30
    auth_token: str = ""                 # TWILIO_AUTH_TOKEN for signature checks
    public_base_url: str = ""            # e.g. https://ai-phone.onrender.com
    allow_unsigned: bool = False
    greeting: str = "Ask your question now."

    @classmethod
    def from_env(cls) -> Config:
        return cls(
            openai_key=_env("OPENAI_API_KEY"),
            model=_env("AI_PHONE_MODEL", "gpt-4o-mini"),
            voice=_env("AI_PHONE_VOICE", "Polly.Joanna"),
            language=_env("AI_PHONE_LANGUAGE", "en-US"),
            rate=_env("AI_PHONE_RATE", "65%"),
            max_words=_env_int("AI_PHONE_MAX_WORDS", 24),
            max_tokens=_env_int("AI_PHONE_MAX_TOKENS", 80),
            speech_timeout=_env("AI_PHONE_SPEECH_TIMEOUT", "3"),
            input_timeout=_env("AI_PHONE_INPUT_TIMEOUT", "10"),
            speech_model=_env("AI_PHONE_SPEECH_MODEL"),
            max_turns=_env_int("AI_PHONE_MAX_TURNS", 30),
            auth_token=_env("TWILIO_AUTH_TOKEN"),
            public_base_url=_env("AI_PHONE_PUBLIC_URL"),
            allow_unsigned=_env_bool("AI_PHONE_ALLOW_UNSIGNED"),
            greeting=_env("AI_PHONE_GREETING", "Ask your question now."),
        )


def clean_for_speech(text: str, max_words: int = 24) -> str:
    """Strip markup, collapse whitespace, and cap the spoken length."""
    text = _CONTROL.sub(" ", text or "")
    text = re.sub(r"(?m)^\s*[-*\u2022]\s*", "", text)   # bullet points
    text = re.sub(r"(?m)^\s*\d+[.)]\s+", "", text)      # numbered lists
    text = _JUNK.sub("", text)
    text = re.sub(r"\s+", " ", text).strip(" -")
    words = text.split()
    if max_words > 0 and len(words) > max_words:
        text = " ".join(words[:max_words]).rstrip(",;:- ") + "."
    return text


def is_goodbye(speech: str) -> bool:
    normalized = re.sub(r"[^a-z ]+", "", speech.lower())
    normalized = re.sub(r"\s+", " ", normalized).strip()
    return normalized in GOODBYE


def ask_llm(question: str, cfg: Config) -> str:
    """One chat completion, trimmed for speech."""
    if not cfg.openai_key:
        raise AssistantError("OPENAI_API_KEY is not set")
    payload = {
        "model": cfg.model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": question},
        ],
        "temperature": 0.4,
        "max_tokens": cfg.max_tokens,
    }
    try:
        response = requests.post(
            "https://api.openai.com/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {cfg.openai_key}",
                "Content-Type": "application/json",
            },
            json=payload,
            # Twilio abandons a webhook after ~15 s, so stay well inside that.
            timeout=(3.05, 8),
        )
    except requests.RequestException as exc:
        raise AssistantError(f"network: {exc}") from exc

    if response.status_code != 200:
        try:
            detail = response.json()["error"]["message"]
        except (ValueError, KeyError, TypeError):
            detail = response.text[:160]
        raise AssistantError(f"API {response.status_code}: {detail}")

    try:
        content = response.json()["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise AssistantError("unexpected API response") from exc

    answer = clean_for_speech(content, cfg.max_words)
    if not answer:
        raise AssistantError("empty answer")
    return answer


# ---------------------------------------------------------------- TwiML helpers


def _attr(value: str) -> str:
    return escape(value, {'"': "&quot;"})


def say(text: str, cfg: Config, *, slow: bool = True) -> str:
    body = escape(text)
    if slow:
        body = f'<prosody rate="{_attr(cfg.rate)}">{body}</prosody>'
    return f'<Say voice="{_attr(cfg.voice)}" language="{_attr(cfg.language)}">{body}</Say>'


def gather(cfg: Config, action: str, inner: str) -> str:
    attrs = [
        'input="speech"',
        f'action="{_attr(action)}"',
        'method="POST"',
        f'language="{_attr(cfg.language)}"',
        f'speechTimeout="{_attr(cfg.speech_timeout)}"',
        f'timeout="{_attr(cfg.input_timeout)}"',
        'actionOnEmptyResult="true"',
        'profanityFilter="false"',
    ]
    if cfg.speech_model:
        attrs.append(f'speechModel="{_attr(cfg.speech_model)}"')
    return "<Gather " + " ".join(attrs) + ">" + inner + "</Gather>"


def twiml(*parts: str) -> Response:
    body = '<?xml version="1.0" encoding="UTF-8"?><Response>' + "".join(parts) + "</Response>"
    return Response(body, mimetype="text/xml")


# ------------------------------------------------------------------- the app


def create_app(cfg: Config | None = None) -> Flask:
    cfg = cfg or Config.from_env()
    app = Flask(__name__)
    app.config["AI_PHONE"] = cfg

    # Render terminates TLS in front of the app.
    from werkzeug.middleware.proxy_fix import ProxyFix

    app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_host=1)

    if not cfg.auth_token and not cfg.allow_unsigned:
        log.warning(
            "TWILIO_AUTH_TOKEN is not set: request signatures are NOT verified. "
            "Anyone who finds the URL can spend your OpenAI credit."
        )
    if not cfg.openai_key:
        log.warning("OPENAI_API_KEY is not set: calls will answer with an error.")

    def base_url() -> str:
        return cfg.public_base_url.rstrip("/") or request.url_root.rstrip("/")

    def action_url(turn: int) -> str:
        return f"{base_url()}/answer?n={turn}"

    def authorized() -> bool:
        if cfg.allow_unsigned or not cfg.auth_token:
            return True
        try:
            from twilio.request_validator import RequestValidator
        except ImportError:
            log.warning("twilio SDK missing: cannot verify signatures")
            return True
        signature = request.headers.get("X-Twilio-Signature", "")
        params = request.form.to_dict(flat=True)
        return RequestValidator(cfg.auth_token).validate(request.url, params, signature)

    def reject() -> Response:
        log.warning("rejected unsigned request from %s", request.remote_addr)
        return Response("Forbidden", status=403, mimetype="text/plain")

    def turn_number() -> int:
        try:
            return max(1, int(request.args.get("n", "1")))
        except ValueError:
            return 1

    @app.get("/")
    def index():
        return jsonify(
            {
                "service": "ai-phone-call",
                "status": "ok",
                "voice": cfg.voice,
                "language": cfg.language,
                "rate": cfg.rate,
                "model": cfg.model,
                "signed_requests": bool(cfg.auth_token) and not cfg.allow_unsigned,
            }
        )

    @app.get("/health")
    def health():
        return jsonify({"ok": True})

    @app.route("/voice", methods=["GET", "POST"])
    def voice():
        if request.method == "POST" and not authorized():
            return reject()
        log.info("call started from %s", request.form.get("From", "unknown"))
        return twiml(gather(cfg, action_url(1), say(cfg.greeting, cfg)))

    @app.post("/answer")
    def answer():
        if not authorized():
            return reject()

        turn = turn_number()
        speech = (request.form.get("SpeechResult") or "").strip()
        log.info("turn=%s confidence=%s speech=%r", turn, request.form.get("Confidence"), speech)

        if turn > cfg.max_turns:
            return twiml(say("This call is too long. Goodbye.", cfg), "<Hangup/>")

        if not speech:
            prompt = say("I did not hear you. Please ask again.", cfg)
            return twiml(gather(cfg, action_url(turn), prompt))

        if is_goodbye(speech):
            return twiml(say("Goodbye.", cfg), "<Hangup/>")

        try:
            reply = ask_llm(speech, cfg)
        except AssistantError as exc:
            log.warning("assistant failed: %s", exc)
            prompt = say("Sorry, I could not reach the assistant. Please ask again.", cfg)
            return twiml(gather(cfg, action_url(turn + 1), prompt))
        except Exception:  # noqa: BLE001 - never drop a live call
            log.exception("unexpected failure")
            prompt = say("Sorry, something went wrong. Please ask again.", cfg)
            return twiml(gather(cfg, action_url(turn + 1), prompt))

        return twiml(gather(cfg, action_url(turn + 1), say(reply, cfg)))

    @app.post("/status")
    def status():
        if not authorized():
            return reject()
        log.info(
            "call %s -> %s",
            request.form.get("CallSid", "?"),
            request.form.get("CallStatus", "?"),
        )
        return Response("", status=204)

    return app


app = create_app()


def selftest(cfg: Config | None = None) -> int:
    """Print sample TwiML without Twilio, so the server can be checked locally."""
    cfg = cfg or Config.from_env()
    client = create_app(cfg).test_client()
    print("GET /health ->", client.get("/health").get_json())
    print("\nPOST /voice ->\n", client.post("/voice").get_data(as_text=True))
    return 0


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        raise SystemExit(selftest())
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "5000")))
