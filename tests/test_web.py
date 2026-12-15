"""Tests for the web studio JSON API, with fake brain/speaker/transcriber."""

from __future__ import annotations

import io
import shutil
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from ai_phone import audio
from ai_phone.config import Settings
from ai_phone.diagnostics import Check
from ai_phone.llm import LLMUnavailableError
from web.app import create_app


def _write_wav(path: Path, seconds: float = 0.15) -> Path:
    frames = int(24000 * seconds)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(24000)
        handle.writeframes(b"\x00\x00" * frames)
    return path


class FakeSpeaker:
    def __init__(self, settings, fail=False, cache_hit=False):
        self.settings = settings
        self.fail = fail
        self.last_cache_hit = cache_hit
        self.rendered = []
        self.closed = False
        self._tmp = Path(tempfile.mkdtemp(prefix="fake_speaker_"))

    def render(self, text, speed=None, mode=None):
        self.rendered.append((text, speed, mode))
        if self.fail:
            raise RuntimeError("gTTS unreachable")
        path = self._tmp / f"clip_{len(self.rendered)}.wav"
        return _write_wav(path)

    def close(self):
        self.closed = True
        shutil.rmtree(self._tmp, ignore_errors=True)


class FakeBrain:
    def __init__(self, settings, conversation):
        self.settings = settings
        self.conversation = conversation
        self.calls = []

    def reply(self, prompt):
        self.calls.append(prompt)
        if prompt == "fail":
            raise RuntimeError("LLM down")
        answer = f"Answer to {prompt}."
        self.conversation.add(prompt, answer)
        return answer


class FakeTranscriber:
    def __init__(self, settings, fail=False, text="what time is it"):
        self.settings = settings
        self.fail = fail
        self.text = text
        self.received = []

    def transcribe_media(self, path):
        path = Path(path)
        self.received.append((path.name, path.stat().st_size))
        if self.fail:
            raise RuntimeError("speech service unavailable")
        return self.text


class WebAppTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ai_phone_webtest_"))
        self.settings = Settings(
            api_key="test-key",
            speed=1.0,
            tts_mode="tempo",
            max_words=20,
            max_seconds=0,
            cache_enabled=False,
        )
        self.brains = []
        self.speakers = []
        self.transcribers = []
        self.speaker_fail = False

        def make_brain(cfg, conversation):
            brain = FakeBrain(cfg, conversation)
            self.brains.append(brain)
            return brain

        def make_speaker(cfg):
            speaker = FakeSpeaker(cfg, fail=self.speaker_fail)
            self.speakers.append(speaker)
            return speaker

        def make_transcriber(cfg):
            transcriber = FakeTranscriber(cfg)
            self.transcribers.append(transcriber)
            return transcriber

        self.env_path = self.tmp / ".env"
        self.env_path.write_text("# keep me\nAI_PHONE_SPEED=0.45\n", encoding="utf-8")
        self.app = create_app(
            self.settings,
            brain_factory=make_brain,
            speaker_factory=make_speaker,
            transcriber_factory=make_transcriber,
            audio_dir=self.tmp / "audio",
            env_path=self.env_path,
        )
        self.client = self.app.test_client()

    def tearDown(self):
        self.app.config["AI_PHONE_STATE"].close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ---------------------------------------------------------------- basics
    def test_index_serves_frontend(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        response.close()
        self.assertIn("TalkMe", body)
        self.assertIn("app.js", body)
        self.assertIn('data-page-target="voice"', body)
        self.assertIn('data-page-target="setup"', body)
        self.assertIn('data-speed="0.25"', body)
        self.assertIn('data-speed="4"', body)
        self.assertNotIn('class="card', body)

    def test_status_and_settings_hide_secrets(self):
        status = self.client.get("/api/status").get_json()
        self.assertEqual(status["service"], "talkme-web")
        self.assertTrue(status["configured"])
        self.assertEqual(status["provider"], "openai")
        self.assertEqual(status["active_model"], "gpt-4o-mini")

        response = self.client.get("/api/settings")
        settings = response.get_json()
        self.assertNotIn("api_key", settings)
        self.assertTrue(settings["has_api_key"])
        self.assertNotIn("test-key", response.get_data(as_text=True))

    def test_settings_update_and_validation(self):
        response = self.client.put(
            "/api/settings",
            json={"speed": 0.6, "tts_mode": "pitch", "max_words": 15},
        )
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["speed"], 0.6)
        self.assertEqual(payload["tts_mode"], "pitch")
        self.assertEqual(payload["max_words"], 15)
        self.assertEqual(self.client.get("/api/settings").get_json()["speed"], 0.6)

        for bad in (
            {"speed": 4.1},
            {"speed": "fast"},
            {"tts_mode": "warp"},
            {"max_words": 1},
            {"history_turns": -1},
            {"stt_lang": "not a language"},
            {"cache_enabled": "yes"},
            {"model": ""},
        ):
            with self.subTest(bad=bad):
                self.assertEqual(self.client.put("/api/settings", json=bad).status_code, 400)

    def test_speech_speed_presets_are_accepted_and_used(self):
        for speed in (0.25, 0.5, 1.0, 2.0, 3.0, 4.0):
            with self.subTest(speed=speed):
                response = self.client.put("/api/settings", json={"speed": speed})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.get_json()["speed"], speed)
        preview = self.client.post("/api/speak", json={"text": "A quick test.", "speed": 4.0})
        self.assertEqual(preview.status_code, 200)
        self.assertEqual(preview.get_json()["speed"], 4.0)
        self.assertEqual(self.speakers[-1].rendered[-1][1], 4.0)

    def test_settings_persist_to_env_file(self):
        response = self.client.put(
            "/api/settings",
            json={"speed": 0.4, "max_words": 18, "persist": True},
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["persisted"])
        text = self.env_path.read_text(encoding="utf-8")
        self.assertIn("# keep me", text)
        self.assertIn("AI_PHONE_SPEED=0.4", text)
        self.assertIn("AI_PHONE_MAX_WORDS=18", text)

    def test_settings_change_reconfigures_memory(self):
        chat = self.client.post("/api/chat", json={"message": "one"}).get_json()
        session_id = chat["session_id"]
        self.assertEqual(
            len(self.client.get(f"/api/history?session_id={session_id}").get_json()["messages"]), 2
        )
        self.client.put("/api/settings", json={"history_turns": 0})
        history = self.client.get(f"/api/history?session_id={session_id}").get_json()
        self.assertEqual(history["messages"], [])

    # ------------------------------------------------------------------ chat
    def test_chat_returns_answer_and_audio(self):
        response = self.client.post("/api/chat", json={"message": "hello"})
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(data["answer"], "Answer to hello.")
        self.assertTrue(data["audio_url"].startswith("/api/audio/"))
        self.assertGreater(data["audio_seconds"], 0)
        self.assertIsNone(data["audio_error"])
        self.assertEqual(data["turns"], 1)
        self.assertGreaterEqual(data["meta"]["llm_ms"], 0)
        self.assertTrue(self.speakers[-1].closed)

        audio_response = self.client.get(data["audio_url"])
        self.assertEqual(audio_response.status_code, 200)
        self.assertEqual(audio_response.mimetype, "audio/wav")
        wav_bytes = audio_response.data
        audio_response.close()
        self.assertTrue(wav_bytes.startswith(b"RIFF"))

    def test_chat_uses_session_memory_and_reset(self):
        first = self.client.post("/api/chat", json={"message": "first"}).get_json()
        session_id = first["session_id"]
        second = self.client.post(
            "/api/chat", json={"message": "second", "session_id": session_id}
        ).get_json()
        self.assertEqual(second["turns"], 2)
        history = self.client.get(f"/api/history?session_id={session_id}").get_json()
        self.assertEqual(len(history["messages"]), 4)
        self.assertEqual(history["messages"][0]["content"], "first")
        self.assertEqual(history["messages"][1]["content"], "Answer to first.")

        reset = self.client.post("/api/reset", json={"session_id": session_id}).get_json()
        self.assertTrue(reset["cleared"])
        third = self.client.post(
            "/api/chat", json={"message": "third", "session_id": session_id}
        ).get_json()
        self.assertEqual(third["turns"], 1)

    def test_chat_validation_and_errors(self):
        self.assertEqual(self.client.post("/api/chat", json={}).status_code, 400)
        self.assertEqual(self.client.post("/api/chat", json={"message": "  "}).status_code, 400)
        self.assertEqual(
            self.client.post("/api/chat", json={"message": "x" * 2001}).status_code, 400
        )
        failure = self.client.post("/api/chat", json={"message": "fail"})
        self.assertEqual(failure.status_code, 502)
        self.assertIn("LLM down", failure.get_json()["error"])

    def test_chat_without_local_model_is_rejected(self):
        def unavailable(cfg, conversation):
            raise LLMUnavailableError(
                "No local AI model found at http://127.0.0.1:11434. Start Ollama."
            )

        app = create_app(
            Settings(),
            brain_factory=unavailable,
            speaker_factory=lambda cfg: FakeSpeaker(cfg),
            audio_dir=self.tmp / "audio2",
            env_path=self.env_path,
        )
        client = app.test_client()
        try:
            response = client.post("/api/chat", json={"message": "hi"})
            self.assertEqual(response.status_code, 400)
            self.assertIn("Ollama", response.get_json()["error"])
        finally:
            app.config["AI_PHONE_STATE"].close()

    def test_status_exposes_local_models(self):
        from unittest.mock import patch

        fake_llm = {
            "available": True,
            "provider": "ollama",
            "active_model": "qwen3.5:4b",
            "requested_model": "auto",
            "models": ["qwen3.5:4b", "qwen3.5:9b"],
            "base_url": "http://127.0.0.1:11434",
            "error": None,
        }
        with patch("web.app.describe_llm", return_value=fake_llm):
            status = self.client.get("/api/status").get_json()
        self.assertTrue(status["configured"])
        self.assertEqual(status["provider"], "ollama")
        self.assertEqual(status["active_model"], "qwen3.5:4b")
        self.assertEqual(status["models"], ["qwen3.5:4b", "qwen3.5:9b"])
        self.assertEqual(status["model"], "qwen3.5:4b")

    def test_chat_keeps_text_answer_when_tts_fails(self):
        self.speaker_fail = True
        response = self.client.post("/api/chat", json={"message": "hello"})
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(data["answer"], "Answer to hello.")
        self.assertIsNone(data["audio_url"])
        self.assertIn("gTTS unreachable", data["audio_error"])

    def test_chat_can_skip_audio(self):
        response = self.client.post("/api/chat", json={"message": "hello", "speak": False})
        data = response.get_json()
        self.assertEqual(data["answer"], "Answer to hello.")
        self.assertIsNone(data["audio_url"])
        self.assertEqual(self.speakers, [])

    # ----------------------------------------------------------------- speak
    def test_speak_cleans_text_and_uses_overrides(self):
        response = self.client.post(
            "/api/speak",
            json={"text": "Hello **world**, e.g. tea.", "speed": 0.35, "mode": "pitch"},
        )
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(data["text"], "Hello world, for example tea.")
        self.assertEqual(data["speed"], 0.35)
        self.assertEqual(data["mode"], "pitch")
        self.assertEqual(self.speakers[-1].rendered[0][1:], (0.35, "pitch"))
        self.assertTrue(data["audio_url"].startswith("/api/audio/"))

    def test_speak_validation(self):
        self.assertEqual(self.client.post("/api/speak", json={"text": ""}).status_code, 400)
        self.assertEqual(
            self.client.post("/api/speak", json={"text": "hi", "speed": 4.1}).status_code, 400
        )
        self.assertEqual(
            self.client.post("/api/speak", json={"text": "hi", "mode": "warp"}).status_code, 400
        )
        self.speaker_fail = True
        self.assertEqual(self.client.post("/api/speak", json={"text": "hi"}).status_code, 502)

    # ------------------------------------------------------------ transcribe
    def test_transcribe_uploads_audio(self):
        response = self.client.post(
            "/api/transcribe",
            data={"audio": (io.BytesIO(b"fake audio bytes"), "take.webm")},
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(data["text"], "what time is it")
        self.assertEqual(self.transcribers[-1].received[0][0], "upload.webm")
        self.assertGreater(self.transcribers[-1].received[0][1], 0)

    def test_transcribe_errors(self):
        missing = self.client.post("/api/transcribe", data={}, content_type="multipart/form-data")
        self.assertEqual(missing.status_code, 400)
        empty = self.client.post(
            "/api/transcribe",
            data={"audio": (io.BytesIO(b""), "empty.webm")},
            content_type="multipart/form-data",
        )
        self.assertEqual(empty.status_code, 400)
        self.transcribers.clear()
        failing = FakeTranscriber(self.settings, fail=True)
        app = create_app(
            self.settings,
            transcriber_factory=lambda cfg: failing,
            audio_dir=self.tmp / "audio3",
            env_path=self.env_path,
        )
        try:
            response = app.test_client().post(
                "/api/transcribe",
                data={"audio": (io.BytesIO(b"data"), "take.webm")},
                content_type="multipart/form-data",
            )
            self.assertEqual(response.status_code, 502)
        finally:
            app.config["AI_PHONE_STATE"].close()

    # --------------------------------------------------------------- devices
    def test_devices_endpoint(self):
        fake_devices = [
            audio.Device(0, "Headset Mic", "MME", 1, 0, 16000.0),
            audio.Device(1, "Headset Out", "MME", 0, 2, 48000.0),
        ]
        with (
            patch("web.app.audio.query_devices", return_value=fake_devices),
            patch("web.app.audio.default_devices", return_value=(0, 1)),
        ):
            response = self.client.get("/api/devices")
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(len(data["devices"]), 2)
        self.assertTrue(data["devices"][0]["is_default_input"])
        self.assertTrue(data["devices"][1]["is_default_output"])
        self.assertEqual(data["default_output"], 1)

    def test_devices_audio_error(self):
        with patch("web.app.audio.query_devices", side_effect=audio.AudioError("no PortAudio")):
            response = self.client.get("/api/devices")
        self.assertEqual(response.status_code, 503)

    # ----------------------------------------------------------------- check
    def test_check_endpoint(self):
        checks = [Check("Python", True, "3.14"), Check("ffmpeg", False, "missing")]
        with patch("web.app.run_checks", return_value=checks):
            response = self.client.get("/api/check")
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertFalse(data["ready"])
        self.assertEqual(len(data["checks"]), 2)
        self.assertEqual(data["checks"][0]["name"], "Python")

    def test_unknown_api_route_is_json(self):
        response = self.client.get("/api/nope")
        self.assertEqual(response.status_code, 404)
        self.assertIn("error", response.get_json())


if __name__ == "__main__":
    unittest.main()
