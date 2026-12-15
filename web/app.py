"""TalkMe web studio backend.

Serves a single-page frontend plus a small JSON API around the existing voice
pipeline. Chat uses a local Ollama model by default; no API key is needed.

    GET  /                    single-page UI
    GET  /api/status          service + current settings summary
    GET  /api/settings        editable settings (secrets never returned)
    PUT  /api/settings        update runtime settings, optionally persist to .env
    POST /api/chat            LLM reply (with per-session memory) + slowed audio
    POST /api/speak           render arbitrary text at a chosen speed/mode
    POST /api/transcribe      transcribe an uploaded browser recording
    GET  /api/audio/<id>      stream a rendered WAV
    GET  /api/history         conversation memory for a session
    POST /api/reset           clear conversation memory for a session
    GET  /api/devices         audio devices visible to PortAudio
    GET  /api/check           structured setup self-check

Run locally:  python main.py --web
              python -m web.app --port 7860 --no-browser
"""

from __future__ import annotations

import argparse
import logging
import re
import shutil
import tempfile
import threading
import time
import uuid
import webbrowser
from dataclasses import replace
from pathlib import Path

from flask import Flask, jsonify, request, send_file, send_from_directory

from ai_phone import __version__, audio
from ai_phone.config import STT_BACKENDS, TTS_MODES, Settings
from ai_phone.diagnostics import run_checks
from ai_phone.envfile import update_env
from ai_phone.llm import (
    Brain,
    LLMUnavailableError,
    clean_for_speech,
    describe_llm,
)
from ai_phone.memory import Conversation
from ai_phone.stt import Transcriber
from ai_phone.tts import Speaker, TTSCache

log = logging.getLogger("talkme.web")

STATIC_DIR = Path(__file__).resolve().parent / "static"
ALLOWED_AUDIO_SUFFIXES = {
    ".wav",
    ".webm",
    ".ogg",
    ".oga",
    ".mp3",
    ".m4a",
    ".mp4",
    ".flac",
    ".aac",
}
_LANG_RE = re.compile(r"^[a-z]{2,3}(?:-[A-Za-z]{2,4})?$")

SETTINGS_TO_ENV = {
    "speed": "AI_PHONE_SPEED",
    "tts_mode": "AI_PHONE_TTS_MODE",
    "tts_lang": "AI_PHONE_LANG",
    "stt_lang": "AI_PHONE_STT_LANG",
    "stt_backend": "AI_PHONE_STT_BACKEND",
    "model": "AI_PHONE_MODEL",
    "max_words": "AI_PHONE_MAX_WORDS",
    "max_seconds": "AI_PHONE_MAX_SECONDS",
    "history_turns": "AI_PHONE_HISTORY_TURNS",
    "history_words": "AI_PHONE_HISTORY_WORDS",
    "system_prompt": "AI_PHONE_SYSTEM_PROMPT",
    "cache_enabled": "AI_PHONE_TTS_CACHE",
    "input_device": "AI_PHONE_INPUT_DEVICE",
    "output_device": "AI_PHONE_OUTPUT_DEVICE",
    "listen_timeout": "AI_PHONE_LISTEN_TIMEOUT",
    "phrase_limit": "AI_PHONE_PHRASE_LIMIT",
    "silence_ms": "AI_PHONE_SILENCE_MS",
}


class SettingsError(ValueError):
    """Invalid settings value supplied by the client."""


# --------------------------------------------------------------- serializers


def settings_to_json(settings: Settings) -> dict[str, object]:
    """Public settings view. Never includes ``api_key``."""
    return {
        "model": settings.model,
        "system_prompt": settings.system_prompt,
        "speed": settings.speed,
        "tts_mode": settings.tts_mode,
        "tts_lang": settings.tts_lang,
        "stt_lang": settings.stt_lang,
        "stt_backend": settings.stt_backend,
        "max_words": settings.max_words,
        "max_seconds": settings.max_seconds,
        "effective_max_words": settings.effective_max_words,
        "history_turns": settings.history_turns,
        "history_words": settings.history_words,
        "cache_enabled": settings.cache_enabled,
        "input_device": settings.input_device,
        "output_device": settings.output_device,
        "listen_timeout": settings.listen_timeout,
        "phrase_limit": settings.phrase_limit,
        "silence_ms": settings.silence_ms,
        "hotkey": settings.hotkey,
        "has_api_key": bool(settings.api_key),
        "base_url": settings.base_url or "",
        "has_llm_credentials": settings.has_llm_credentials,
    }


# ------------------------------------------------------------ settings input


def _number(data: dict, key: str, low: float, high: float, *, integer: bool = False):
    value = data[key]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SettingsError(f"{key} must be a number")
    if integer:
        if int(value) != value:
            raise SettingsError(f"{key} must be a whole number")
        value = int(value)
    else:
        value = float(value)
    if not low <= value <= high:
        raise SettingsError(f"{key} must be between {low:g} and {high:g}")
    return value


def _device_value(data: dict, key: str) -> int | None:
    value = data[key]
    if value is None or value == "":
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SettingsError(f"{key} must be a device index or null")
    if int(value) != value or int(value) < 0:
        raise SettingsError(f"{key} must be a non-negative device index or null")
    return int(value)


def parse_settings_changes(data: object) -> dict[str, object]:
    """Validate a partial settings update from JSON, returning clean changes."""
    if not isinstance(data, dict):
        raise SettingsError("Send a JSON object of settings to change")

    changes: dict[str, object] = {}

    if "speed" in data:
        changes["speed"] = _number(data, "speed", 0.2, 4.0)
    if "tts_mode" in data:
        mode = str(data["tts_mode"]).strip().lower()
        if mode not in TTS_MODES:
            raise SettingsError(f"tts_mode must be one of {', '.join(sorted(TTS_MODES))}")
        changes["tts_mode"] = mode
    if "tts_lang" in data:
        lang = str(data["tts_lang"]).strip()
        if not _LANG_RE.match(lang):
            raise SettingsError("tts_lang must look like 'en' or 'en-US'")
        changes["tts_lang"] = lang.split("-")[0].lower()
    if "stt_lang" in data:
        lang = str(data["stt_lang"]).strip()
        if not _LANG_RE.match(lang):
            raise SettingsError("stt_lang must look like 'en-US'")
        changes["stt_lang"] = lang
    if "stt_backend" in data:
        backend = str(data["stt_backend"]).strip().lower()
        if backend not in STT_BACKENDS:
            raise SettingsError(f"stt_backend must be one of {', '.join(sorted(STT_BACKENDS))}")
        changes["stt_backend"] = backend
    if "model" in data:
        model = str(data["model"]).strip()
        if not model or len(model) > 100 or "\n" in model:
            raise SettingsError("model must be a single non-empty line (max 100 chars)")
        changes["model"] = model
    if "system_prompt" in data:
        prompt = str(data["system_prompt"]).strip()
        if not prompt or len(prompt) > 4000:
            raise SettingsError("system_prompt must be 1-4000 characters")
        changes["system_prompt"] = prompt
    if "max_words" in data:
        changes["max_words"] = _number(data, "max_words", 3, 80, integer=True)
    if "max_seconds" in data:
        changes["max_seconds"] = _number(data, "max_seconds", 0, 300)
    if "history_turns" in data:
        changes["history_turns"] = _number(data, "history_turns", 0, 20, integer=True)
    if "history_words" in data:
        changes["history_words"] = _number(data, "history_words", 0, 1000, integer=True)
    if "cache_enabled" in data:
        value = data["cache_enabled"]
        if not isinstance(value, bool):
            raise SettingsError("cache_enabled must be true or false")
        changes["cache_enabled"] = value
    if "input_device" in data:
        changes["input_device"] = _device_value(data, "input_device")
    if "output_device" in data:
        changes["output_device"] = _device_value(data, "output_device")
    if "listen_timeout" in data:
        changes["listen_timeout"] = _number(data, "listen_timeout", 1, 60)
    if "phrase_limit" in data:
        changes["phrase_limit"] = _number(data, "phrase_limit", 1, 60)
    if "silence_ms" in data:
        changes["silence_ms"] = _number(data, "silence_ms", 200, 5000, integer=True)
    if "hotkey" in data:
        hotkey = str(data["hotkey"]).strip()
        if not hotkey or len(hotkey) > 60:
            raise SettingsError("hotkey must be 1-60 characters")
        changes["hotkey"] = hotkey
    return changes


def persist_changes(changes: dict[str, object], env_path: Path) -> bool:
    """Write non-secret AI_PHONE_* settings into ``.env``."""
    updates: dict[str, object | None] = {}
    for key, value in changes.items():
        env_key = SETTINGS_TO_ENV.get(key)
        if not env_key:
            continue
        if value is None:
            updates[env_key] = None
        elif isinstance(value, bool):
            updates[env_key] = "1" if value else "0"
        else:
            updates[env_key] = value
    if not updates:
        return False
    update_env(env_path, updates)
    return True


# -------------------------------------------------------------- app state


class WebState:
    """Thread-safe runtime state: current settings, sessions, rendered audio."""

    def __init__(self, settings: Settings, audio_dir: Path | str | None = None) -> None:
        self.lock = threading.RLock()
        self.settings = settings
        self.sessions: dict[str, Conversation] = {}
        self.session_seen: dict[str, float] = {}
        self.audio: dict[str, dict[str, object]] = {}
        self.audio_dir = (
            Path(audio_dir)
            if audio_dir is not None
            else Path(tempfile.mkdtemp(prefix="ai_phone_web_"))
        )
        self.session_ttl = 3600.0
        self.audio_ttl = 3600.0
        self.max_audio = 60

    def settings_snapshot(self) -> Settings:
        with self.lock:
            return self.settings

    def conversation(self, session_id: object) -> tuple[str, Conversation]:
        with self.lock:
            now = time.time()
            self._prune_locked(now)
            sid = session_id if isinstance(session_id, str) and session_id else None
            if not sid or sid not in self.sessions:
                sid = uuid.uuid4().hex
                self.sessions[sid] = Conversation(
                    self.settings.history_turns, self.settings.history_words
                )
            self.session_seen[sid] = now
            return sid, self.sessions[sid]

    def reset_session(self, session_id: object) -> bool:
        with self.lock:
            if isinstance(session_id, str) and session_id in self.sessions:
                self.sessions[session_id].clear()
                return True
            return False

    def snapshot_session(self, session_id: object) -> list[dict[str, str]]:
        with self.lock:
            if isinstance(session_id, str) and session_id in self.sessions:
                return self.sessions[session_id].snapshot()
            return []

    def update_settings(self, changes: dict[str, object]) -> Settings:
        with self.lock:
            self.settings = replace(self.settings, **changes)
            for conversation in self.sessions.values():
                conversation.reconfigure(self.settings.history_turns, self.settings.history_words)
            return self.settings

    def store_audio(self, source: Path, seconds: float, cache_hit: bool) -> str:
        with self.lock:
            now = time.time()
            self._prune_locked(now)
            self.audio_dir.mkdir(parents=True, exist_ok=True)
            audio_id = uuid.uuid4().hex
            target = self.audio_dir / f"{audio_id}.wav"
            shutil.copyfile(source, target)
            self.audio[audio_id] = {
                "path": target,
                "seconds": seconds,
                "cache_hit": cache_hit,
                "created": now,
            }
            while len(self.audio) > self.max_audio:
                oldest_id = min(self.audio, key=lambda key: self.audio[key]["created"])
                entry = self.audio.pop(oldest_id)
                try:
                    Path(entry["path"]).unlink(missing_ok=True)
                except OSError:
                    pass
            return audio_id

    def audio_entry(self, audio_id: str) -> dict[str, object] | None:
        with self.lock:
            return self.audio.get(audio_id)

    def _prune_locked(self, now: float) -> None:
        for sid in list(self.sessions):
            if now - self.session_seen.get(sid, 0.0) > self.session_ttl:
                del self.sessions[sid]
                self.session_seen.pop(sid, None)
        for audio_id in list(self.audio):
            entry = self.audio[audio_id]
            if now - float(entry["created"]) > self.audio_ttl:
                self.audio.pop(audio_id, None)
                try:
                    Path(entry["path"]).unlink(missing_ok=True)
                except OSError:
                    pass

    def close(self) -> None:
        with self.lock:
            shutil.rmtree(self.audio_dir, ignore_errors=True)


# ------------------------------------------------------------- render helper


def _render_speech(
    state: WebState,
    settings: Settings,
    text: str,
    speaker_factory,
    *,
    speed: float | None = None,
    mode: str | None = None,
) -> tuple[dict[str, object] | None, str | None]:
    """Render slowed speech and copy it into the served audio store."""
    started = time.perf_counter()
    speaker = speaker_factory(settings)
    try:
        wav = speaker.render(text, speed=speed, mode=mode)
        seconds = audio.wav_seconds(wav)
        cache_hit = bool(getattr(speaker, "last_cache_hit", False))
        audio_id = state.store_audio(Path(wav), seconds, cache_hit)
    except Exception as exc:  # noqa: BLE001 - surfaced to the UI as a warning
        log.warning("speech render failed: %s", exc)
        return None, str(exc)
    finally:
        close = getattr(speaker, "close", None)
        if callable(close):
            try:
                close()
            except Exception:  # noqa: BLE001
                pass
    info = {
        "audio_url": f"/api/audio/{audio_id}",
        "audio_seconds": round(seconds, 2),
        "tts_ms": int((time.perf_counter() - started) * 1000),
        "cache_hit": cache_hit,
    }
    return info, None


# --------------------------------------------------------------- app factory


def create_app(
    settings: Settings | None = None,
    *,
    brain_factory=None,
    speaker_factory=None,
    transcriber_factory=None,
    audio_dir: Path | str | None = None,
    env_path: Path | str | None = None,
) -> Flask:
    settings = settings or Settings.from_env()
    state = WebState(settings, audio_dir=audio_dir)
    make_brain = brain_factory or (lambda cfg, conversation: Brain(cfg, conversation=conversation))
    make_speaker = speaker_factory or (lambda cfg: Speaker(cfg))
    make_transcriber = transcriber_factory or (
        lambda cfg: Transcriber(language=cfg.stt_lang, backend=cfg.stt_backend, api_key=cfg.api_key)
    )
    dotenv_path = Path(env_path) if env_path is not None else Path.cwd() / ".env"

    app = Flask(__name__, static_folder=str(STATIC_DIR), static_url_path="/static")
    app.config["MAX_CONTENT_LENGTH"] = 12 * 1024 * 1024
    app.config["AI_PHONE_STATE"] = state
    app.config["AI_PHONE_DOTENV"] = dotenv_path

    def error(message: str, status: int):
        return jsonify({"error": message}), status

    def json_body() -> dict | None:
        data = request.get_json(silent=True)
        return data if isinstance(data, dict) else None

    # ------------------------------------------------------------- frontend
    @app.get("/")
    def index():
        return send_from_directory(STATIC_DIR, "index.html")

    @app.get("/favicon.ico")
    def favicon():
        return send_from_directory(STATIC_DIR, "favicon.svg", mimetype="image/svg+xml")

    # --------------------------------------------------------------- status
    @app.get("/api/status")
    def api_status():
        current = state.settings_snapshot()
        llm = describe_llm(current)
        cache_files = 0
        if current.cache_enabled:
            try:
                cache_files = TTSCache.default(current.cache_dir).count()
            except Exception:  # noqa: BLE001
                cache_files = 0
        return jsonify(
            {
                "ok": True,
                "service": "talkme-web",
                "version": __version__,
                "configured": bool(llm["available"]),
                "provider": llm["provider"],
                "active_model": llm["active_model"],
                "models": llm["models"],
                "llm_error": llm["error"],
                "model": llm["active_model"] or current.model,
                "speed": current.speed,
                "tts_mode": current.tts_mode,
                "tts_lang": current.tts_lang,
                "stt_lang": current.stt_lang,
                "stt_backend": current.stt_backend,
                "effective_max_words": current.effective_max_words,
                "cache_enabled": current.cache_enabled,
                "cache_files": cache_files,
            }
        )

    # ------------------------------------------------------------- settings
    @app.get("/api/settings")
    def api_settings_get():
        return jsonify(settings_to_json(state.settings_snapshot()))

    @app.put("/api/settings")
    def api_settings_put():
        data = request.get_json(silent=True)
        try:
            changes = parse_settings_changes(data)
        except SettingsError as exc:
            return error(str(exc), 400)

        # Validate the combined result before committing anything.
        try:
            current = state.settings_snapshot()
            replace(current, **changes)
        except (TypeError, ValueError) as exc:
            return error(str(exc), 400)

        persisted = False
        if changes and bool(data.get("persist")):
            try:
                persist_changes(changes, dotenv_path)
                persisted = True
            except OSError as exc:
                state.update_settings(changes)
                return error(f"Settings applied for this run, but saving .env failed: {exc}", 500)

        updated = state.update_settings(changes) if changes else current
        payload = settings_to_json(updated)
        payload["persisted"] = persisted
        return jsonify(payload)

    # ----------------------------------------------------------------- chat
    @app.post("/api/chat")
    def api_chat():
        data = json_body()
        if data is None:
            return error("Send a JSON body with a 'message' field.", 400)
        message = str(data.get("message") or "").strip()
        if not message:
            return error("Type or say something first.", 400)
        if len(message) > 2000:
            return error("That message is too long (max 2000 characters).", 400)

        current = state.settings_snapshot()
        session_id, conversation = state.conversation(data.get("session_id"))
        started = time.perf_counter()
        try:
            brain = make_brain(current, conversation)
            answer = brain.reply(message)
        except LLMUnavailableError as exc:
            return error(str(exc), 400)
        except Exception as exc:  # noqa: BLE001 - network/auth errors are user-facing
            log.warning("chat failed: %s", exc)
            detail = str(exc).strip()[:300] or exc.__class__.__name__
            return error(f"The assistant could not answer: {detail}", 502)
        llm_ms = int((time.perf_counter() - started) * 1000)

        response: dict[str, object] = {
            "session_id": session_id,
            "question": message,
            "answer": answer,
            "audio_url": None,
            "audio_seconds": None,
            "audio_error": None,
            "turns": len(conversation),
            "meta": {
                "llm_ms": llm_ms,
                "tts_ms": 0,
                "total_ms": llm_ms,
                "speed": current.speed,
                "mode": current.tts_mode,
                "effective_max_words": current.effective_max_words,
                "cache_hit": False,
            },
        }

        if bool(data.get("speak", True)):
            info, speech_error = _render_speech(
                state, current, answer, make_speaker, speed=current.speed, mode=current.tts_mode
            )
            if info is not None:
                response.update(info)
                response["meta"].update(
                    tts_ms=info["tts_ms"],
                    total_ms=llm_ms + int(info["tts_ms"]),
                    cache_hit=info["cache_hit"],
                )
            else:
                response["audio_error"] = speech_error
        return jsonify(response)

    # ------------------------------------------------------------ speak test
    @app.post("/api/speak")
    def api_speak():
        data = json_body()
        if data is None:
            return error("Send a JSON body with a 'text' field.", 400)
        raw_text = str(data.get("text") or "").strip()
        if not raw_text:
            return error("Type something to speak first.", 400)
        if len(raw_text) > 1500:
            return error("Text is too long for a preview (max 1500 characters).", 400)

        current = state.settings_snapshot()
        speed = current.speed
        mode = current.tts_mode
        try:
            if data.get("speed") is not None:
                speed = _number(data, "speed", 0.2, 4.0)
            if data.get("mode") is not None:
                mode = str(data["mode"]).strip().lower()
                if mode not in TTS_MODES:
                    raise SettingsError(f"mode must be one of {', '.join(sorted(TTS_MODES))}")
        except SettingsError as exc:
            return error(str(exc), 400)

        text = clean_for_speech(raw_text, 0)
        if not text:
            return error("Nothing speakable was left after cleaning that text.", 400)

        info, speech_error = _render_speech(
            state, current, text, make_speaker, speed=speed, mode=mode
        )
        if info is None:
            return error(f"Could not render speech: {speech_error}", 502)
        return jsonify(
            {
                "text": text,
                "speed": speed,
                "mode": mode,
                "language": current.tts_lang,
                **info,
            }
        )

    # ----------------------------------------------------------- transcribe
    @app.post("/api/transcribe")
    def api_transcribe():
        upload = request.files.get("audio")
        if upload is None:
            return error("No audio upload found (expected multipart field 'audio').", 400)
        suffix = Path(upload.filename or "audio.webm").suffix.lower()
        if suffix not in ALLOWED_AUDIO_SUFFIXES:
            suffix = ".webm"

        current = state.settings_snapshot()
        with tempfile.TemporaryDirectory(prefix="ai_phone_upload_") as tmp:
            upload_path = Path(tmp) / f"upload{suffix}"
            upload.save(str(upload_path))
            if upload_path.stat().st_size == 0:
                return error("The recording was empty.", 400)
            try:
                transcriber = make_transcriber(current)
                text = transcriber.transcribe_media(upload_path)
            except Exception as exc:  # noqa: BLE001 - ffmpeg/STT failures
                log.warning("transcription failed: %s", exc)
                return error(f"Transcription failed: {exc}", 502)

        text = (text or "").strip()
        return jsonify(
            {
                "text": text,
                "backend": current.stt_backend,
                "detail": None
                if text
                else "Speech was not recognized. Try again closer to the mic.",
            }
        )

    # --------------------------------------------------------------- audio
    @app.get("/api/audio/<audio_id>")
    def api_audio(audio_id: str):
        entry = state.audio_entry(audio_id)
        if entry is None:
            return error("Audio clip not found or expired.", 404)
        path = Path(entry["path"])
        if not path.exists():
            return error("Audio clip not found or expired.", 404)
        return send_file(path, mimetype="audio/wav", conditional=True, max_age=3600)

    # ------------------------------------------------------------- history
    @app.get("/api/history")
    def api_history():
        session_id = request.args.get("session_id", "")
        return jsonify(
            {
                "session_id": session_id,
                "messages": state.snapshot_session(session_id),
            }
        )

    @app.post("/api/reset")
    def api_reset():
        data = json_body() or {}
        cleared = state.reset_session(data.get("session_id"))
        return jsonify({"ok": True, "cleared": cleared})

    # ------------------------------------------------------------- devices
    @app.get("/api/devices")
    def api_devices():
        try:
            devices = audio.query_devices()
            default_in, default_out = audio.default_devices()
        except audio.AudioError as exc:
            return error(str(exc), 503)
        payload = [
            {
                "index": device.index,
                "name": device.name,
                "hostapi": device.hostapi,
                "inputs": device.inputs,
                "outputs": device.outputs,
                "default_samplerate": device.default_samplerate,
                "is_input": device.is_input,
                "is_output": device.is_output,
                "is_default_input": device.index == default_in,
                "is_default_output": device.index == default_out,
            }
            for device in devices
        ]
        return jsonify(
            {
                "devices": payload,
                "default_input": default_in,
                "default_output": default_out,
            }
        )

    # --------------------------------------------------------------- check
    @app.get("/api/check")
    def api_check():
        try:
            checks = run_checks(state.settings_snapshot())
        except Exception as exc:  # noqa: BLE001 - diagnostics must never 500
            return error(f"Self-check crashed: {exc}", 500)
        payload = [check.as_dict() for check in checks]
        return jsonify({"ready": all(item["ok"] for item in payload), "checks": payload})

    # ------------------------------------------------------------- errors
    @app.errorhandler(404)
    def handle_404(_exc):
        if request.path.startswith("/api/"):
            return error("Not found.", 404)
        return error("Not found.", 404)

    @app.errorhandler(405)
    def handle_405(_exc):
        return error("Method not allowed.", 405)

    @app.errorhandler(413)
    def handle_413(_exc):
        return error("Upload is too large (max 12 MB).", 413)

    @app.errorhandler(500)
    def handle_500(_exc):
        return error("Unexpected server error. Check the terminal log.", 500)

    return app


def run_server(
    settings: Settings | None = None,
    host: str = "127.0.0.1",
    port: int = 7860,
    open_browser: bool = True,
) -> int:
    app = create_app(settings)
    state: WebState = app.config["AI_PHONE_STATE"]
    current = state.settings_snapshot()
    llm = describe_llm(current)
    display_host = "127.0.0.1" if host in {"0.0.0.0", "::"} else host
    url = f"http://{display_host}:{port}"
    print("TalkMe web studio")
    print(f"  URL   : {url}")
    if llm["available"]:
        print(f"  Model : {llm['active_model']} via {llm['provider']} (no API key needed)")
    else:
        print(f"  Model : offline — {llm['error']}")
    print(
        f"  Voice : {current.speed:.2f}x ({current.tts_mode}) | "
        f"<= {current.effective_max_words} words"
    )
    print(
        f"  Cache : {'on' if current.cache_enabled else 'off'} | history {current.history_turns} turns"
    )
    print("Press Ctrl+C to stop.")
    if open_browser:
        threading.Timer(0.9, lambda: webbrowser.open(url)).start()
    try:
        app.run(host=host, port=port, debug=False, threaded=True, use_reloader=False)
    except KeyboardInterrupt:
        print("\n[web] stopped")
    finally:
        state.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="web.app", description="TalkMe web studio (frontend + JSON API)"
    )
    parser.add_argument("--host", default="127.0.0.1", help="host to bind (default 127.0.0.1)")
    parser.add_argument("--port", type=int, default=7860, help="port to listen on (default 7860)")
    parser.add_argument("--no-browser", action="store_true", help="do not open a browser tab")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO)
    return run_server(host=args.host, port=args.port, open_browser=not args.no_browser)


if __name__ == "__main__":
    raise SystemExit(main())
