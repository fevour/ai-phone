"""Tests for the v0.2 logic: memory, speech cleanup, budgets, cache, envfile."""

from __future__ import annotations

import os
import tempfile
import time
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from ai_phone.config import Settings, effective_max_words
from ai_phone.envfile import quote_env_value, update_env
from ai_phone.llm import (
    Brain,
    LLMUnavailableError,
    OllamaModel,
    clean_for_speech,
    describe_llm,
    pick_model,
    resolve_connection,
)
from ai_phone.memory import Conversation
from ai_phone.tts import Speaker, TTSCache


class ConversationTests(unittest.TestCase):
    def test_turn_limit_drops_oldest(self):
        conversation = Conversation(max_turns=2, max_words=0)
        conversation.add("q1", "a1")
        conversation.add("q2", "a2")
        conversation.add("q3", "a3")
        self.assertEqual(len(conversation), 2)
        self.assertEqual(
            conversation.messages("q4"),
            [
                {"role": "user", "content": "q2"},
                {"role": "assistant", "content": "a2"},
                {"role": "user", "content": "q3"},
                {"role": "assistant", "content": "a3"},
                {"role": "user", "content": "q4"},
            ],
        )

    def test_word_budget_drops_oldest_but_keeps_latest(self):
        conversation = Conversation(max_turns=5, max_words=10)
        conversation.add("one two three", "four five six")  # 6 words
        conversation.add("seven eight", "nine ten")  # +4 = 10
        self.assertEqual(len(conversation), 2)
        conversation.add("eleven twelve", "thirteen")  # +3, over budget
        self.assertEqual(len(conversation), 2)
        self.assertEqual(
            [turn.user for turn in conversation.turns],
            ["seven eight", "eleven twelve"],
        )

    def test_single_huge_turn_is_kept(self):
        conversation = Conversation(max_turns=3, max_words=2)
        conversation.add("one two three four", "five six")
        self.assertEqual(len(conversation), 1)

    def test_zero_turns_disables_storage(self):
        conversation = Conversation(max_turns=0, max_words=100)
        conversation.add("hello", "hi")
        self.assertEqual(len(conversation), 0)
        self.assertEqual(conversation.messages("next"), [{"role": "user", "content": "next"}])

    def test_empty_content_is_ignored(self):
        conversation = Conversation(max_turns=3, max_words=100)
        conversation.add("  ", "answer")
        conversation.add("question", "")
        self.assertEqual(len(conversation), 0)

    def test_reconfigure_trims_and_clear(self):
        conversation = Conversation(max_turns=3, max_words=100)
        conversation.add("q1", "a1")
        conversation.add("q2", "a2")
        conversation.reconfigure(max_turns=1, max_words=100)
        self.assertEqual(len(conversation), 1)
        self.assertEqual(conversation.turns[0].user, "q2")
        conversation.reconfigure(max_turns=0, max_words=100)
        self.assertEqual(len(conversation), 0)
        conversation.add("q1", "a1")
        conversation.clear()
        self.assertEqual(conversation.snapshot(), [])

    def test_snapshot_is_flat_role_content(self):
        conversation = Conversation(max_turns=2, max_words=100)
        conversation.add("hello", "hi there")
        self.assertEqual(
            conversation.snapshot(),
            [
                {"role": "user", "content": "hello"},
                {"role": "assistant", "content": "hi there"},
            ],
        )


class SpeechCleanupTests(unittest.TestCase):
    def test_markdown_link_keeps_label_and_urls_are_dropped(self):
        self.assertEqual(
            clean_for_speech("Read [the guide](https://example.com/x) now.", 20),
            "Read the guide now.",
        )
        self.assertEqual(
            clean_for_speech("Visit https://example.com today.", 20),
            "Visit today.",
        )

    def test_emoji_is_removed(self):
        self.assertEqual(clean_for_speech("Hello 😊 world", 20), "Hello world")

    def test_symbols_and_abbreviations_are_spoken(self):
        self.assertEqual(
            clean_for_speech("Use 50% & stir, e.g. tea.", 20),
            "Use 50 percent and stir, for example tea.",
        )
        self.assertEqual(
            clean_for_speech("Dr. Smith vs. Mr. Jones", 20), "Doctor Smith versus Mister Jones"
        )
        self.assertEqual(clean_for_speech("It costs $5 today.", 20), "It costs 5 dollars today.")

    def test_zero_word_cap_disables_trimming(self):
        long_text = " ".join(["word"] * 60) + "."
        self.assertEqual(len(clean_for_speech(long_text, 0).split()), 60)

    def test_sentence_cap_keeps_whole_sentences(self):
        text = "First sentence here. Second sentence here. Third sentence here."
        self.assertEqual(
            clean_for_speech(text, 6),
            "First sentence here. Second sentence here.",
        )

    def test_sentence_cap_clips_overflowing_sentence(self):
        text = "First sentence here. Second sentence here. Third sentence here."
        self.assertEqual(
            clean_for_speech(text, 5),
            "First sentence here. Second sentence.",
        )


class BudgetTests(unittest.TestCase):
    def test_budget_limits_at_very_slow_speed(self):
        self.assertEqual(effective_max_words(20, 0.45, 30.0), 20)
        self.assertEqual(effective_max_words(20, 0.2, 30.0), 15)

    def test_budget_disabled_with_zero_seconds(self):
        self.assertEqual(effective_max_words(20, 0.2, 0.0), 20)

    def test_budget_never_below_four_words(self):
        self.assertEqual(effective_max_words(20, 0.2, 1.0), 4)

    def test_settings_property_uses_speed_and_seconds(self):
        settings = Settings(speed=0.2, max_words=20, max_seconds=30.0)
        self.assertEqual(settings.effective_max_words, 15)
        self.assertEqual(Settings(speed=0.45, max_words=20, max_seconds=0).effective_max_words, 20)

    def test_new_settings_are_clamped(self):
        settings = Settings(max_seconds=-5, history_turns=-1, history_words=-2)
        self.assertEqual(settings.max_seconds, 0.0)
        self.assertEqual(settings.history_turns, 0)
        self.assertEqual(settings.history_words, 0)

    def test_high_speech_speeds_are_supported(self):
        for speed in (0.25, 0.5, 1.0, 2.0, 3.0, 4.0):
            with self.subTest(speed=speed):
                self.assertEqual(Settings(speed=speed).speed, speed)


class _FakeCompletions:
    def __init__(self, answers):
        self.answers = list(answers)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=answer))])


class _FakeClient:
    def __init__(self, answers):
        self.chat = SimpleNamespace(completions=_FakeCompletions(answers))


class BrainMemoryTests(unittest.TestCase):
    def test_follow_up_questions_include_history(self):
        settings = Settings(api_key="test", history_turns=2, max_words=20, max_seconds=0)
        brain = Brain(settings)
        self.assertIsNotNone(brain.conversation)
        brain.client = _FakeClient(["**Hello** there.", "Second answer.", "Third answer."])

        self.assertEqual(brain.reply("first question"), "Hello there.")
        self.assertEqual(brain.reply("second question"), "Second answer.")
        self.assertEqual(brain.reply("third question"), "Third answer.")

        calls = brain.client.chat.completions.calls
        first_messages = calls[0]["messages"]
        self.assertEqual([message["role"] for message in first_messages], ["system", "user"])
        third_messages = calls[2]["messages"]
        self.assertEqual(
            [(message["role"], message["content"]) for message in third_messages[1:]],
            [
                ("user", "first question"),
                ("assistant", "Hello there."),
                ("user", "second question"),
                ("assistant", "Second answer."),
                ("user", "third question"),
            ],
        )
        # Third call is still within the 2-turn window; adding a fourth drops turn 1.
        brain.client.chat.completions.answers.append("Fourth answer.")
        brain.reply("fourth question")
        fourth_messages = brain.client.chat.completions.calls[3]["messages"]
        contents = [message["content"] for message in fourth_messages]
        self.assertNotIn("first question", contents)
        self.assertIn("third question", contents)

    def test_history_disabled(self):
        settings = Settings(api_key="test", history_turns=0)
        brain = Brain(settings)
        self.assertIsNone(brain.conversation)
        brain.client = _FakeClient(["One.", "Two."])
        brain.reply("first")
        brain.reply("second")
        second_messages = brain.client.chat.completions.calls[1]["messages"]
        self.assertEqual(len(second_messages), 2)  # system + user only

    def test_failed_request_does_not_pollute_memory(self):
        settings = Settings(api_key="test", history_turns=3)
        brain = Brain(settings)
        brain.client = _FakeClient([RuntimeError("boom"), RuntimeError("boom")])
        with patch("ai_phone.llm.time.sleep"):
            with self.assertRaises(RuntimeError):
                brain.reply("bad question")
        self.assertEqual(len(brain.conversation), 0)

    def test_word_budget_is_applied_to_model_output(self):
        settings = Settings(
            api_key="test", speed=0.45, max_words=20, max_seconds=0, history_turns=0
        )
        brain = Brain(settings)
        long_answer = " ".join(f"word{i}" for i in range(60)) + "."
        brain.client = _FakeClient([long_answer])
        answer = brain.reply("talk a lot")
        self.assertLessEqual(len(answer.split()), 20)

    def test_external_conversation_is_shared(self):
        conversation = Conversation(max_turns=3, max_words=100)
        brain = Brain(Settings(api_key="test"), conversation=conversation)
        brain.client = _FakeClient(["Sure."])
        brain.reply("hello")
        self.assertEqual(len(conversation), 1)
        brain.reset()
        self.assertEqual(len(conversation), 0)


class LocalModelTests(unittest.TestCase):
    MODELS = [
        OllamaModel("moondream:latest", 2_000_000_000, "1B"),
        OllamaModel("hf.co/unsloth/Qwen3-Coder-30B-GGUF:Q4_K_M", 18_000_000_000, "30.5B"),
        OllamaModel("qwen3.5:9b", 6_600_000_000, "9.7B"),
        OllamaModel("qwen3.5:4b", 3_400_000_000, "4.7B"),
        OllamaModel("gpt-oss:20b", 13_800_000_000, "20.9B"),
    ]

    def test_auto_pick_prefers_fast_chat_model(self):
        self.assertEqual(pick_model(self.MODELS, "auto"), "qwen3.5:4b")

    def test_explicit_model_is_respected_and_checked(self):
        self.assertEqual(pick_model(self.MODELS, "qwen3.5:9b"), "qwen3.5:9b")
        self.assertEqual(pick_model(self.MODELS, "qwen3.5:4b"), "qwen3.5:4b")
        with self.assertRaises(LLMUnavailableError):
            pick_model(self.MODELS, "does-not-exist")

    def test_empty_model_list_raises(self):
        with self.assertRaises(LLMUnavailableError):
            pick_model([], "auto")

    def test_default_settings_use_local_ollama_without_api_key(self):
        settings = Settings()
        self.assertEqual(settings.model, "auto")
        with (
            patch("ai_phone.llm.list_ollama_models", return_value=self.MODELS) as mocked,
            patch.dict(os.environ, {"OLLAMA_HOST": ""}, clear=False),
        ):
            connection = resolve_connection(settings)
        self.assertEqual(connection.provider, "ollama")
        self.assertEqual(connection.model, "qwen3.5:4b")
        self.assertEqual(connection.root_url, "http://127.0.0.1:11434")
        self.assertEqual(connection.api_key, "")
        self.assertIn("qwen3.5:4b", connection.models)
        mocked.assert_called_once()

    def test_unreachable_ollama_gives_clear_error(self):
        with patch("ai_phone.llm.list_ollama_models", side_effect=ConnectionError("refused")):
            with self.assertRaises(LLMUnavailableError) as caught:
                resolve_connection(Settings())
        self.assertIn("Ollama", str(caught.exception))
        self.assertIn("qwen3.5:4b", str(caught.exception))

    def test_describe_llm_reports_offline_gracefully(self):
        with patch("ai_phone.llm.list_ollama_models", side_effect=ConnectionError("refused")):
            info = describe_llm(Settings())
        self.assertFalse(info["available"])
        self.assertEqual(info["provider"], "none")
        self.assertIn("Ollama", info["error"])

    def test_ollama_v1_base_url_is_normalized_to_native_root(self):
        settings = Settings(base_url="http://localhost:11434/v1", api_key="ollama")
        with patch("ai_phone.llm.list_ollama_models", return_value=self.MODELS) as mocked:
            connection = resolve_connection(settings)
        self.assertEqual(connection.provider, "ollama")
        self.assertEqual(connection.root_url, "http://localhost:11434")
        self.assertEqual(mocked.call_args.args[0], "http://localhost:11434")

    def test_local_brain_uses_think_false_and_cleans_text(self):
        settings = Settings(history_turns=0, max_words=20, max_seconds=0, system_prompt="Be brief.")
        with patch("ai_phone.llm.list_ollama_models", return_value=self.MODELS):
            brain = Brain(settings)
        self.assertEqual(brain.provider, "ollama")
        self.assertEqual(brain.model, "qwen3.5:4b")

        response = {"message": {"content": "**Boil water** and pour it over the leaves."}}
        with patch("ai_phone.llm._http_json", return_value=response) as mocked:
            answer = brain.reply("how do I make tea?")

        self.assertEqual(answer, "Boil water and pour it over the leaves.")
        url, payload = mocked.call_args.args[0], mocked.call_args.args[1]
        self.assertEqual(url, "http://127.0.0.1:11434/api/chat")
        self.assertEqual(payload["model"], "qwen3.5:4b")
        self.assertIs(payload["think"], False)
        self.assertIs(payload["stream"], False)
        self.assertEqual(payload["messages"][0]["content"], "Be brief.")
        self.assertEqual(payload["messages"][-1]["content"], "how do I make tea?")
        self.assertGreaterEqual(payload["options"]["num_predict"], 32)

    def test_local_brain_retries_without_think_when_rejected(self):
        settings = Settings(history_turns=0)
        with patch("ai_phone.llm.list_ollama_models", return_value=self.MODELS):
            brain = Brain(settings)
        response = {"message": {"content": "Fine."}}
        with patch(
            "ai_phone.llm._http_json",
            side_effect=[RuntimeError("HTTP 400: unknown field think"), response],
        ) as mocked:
            self.assertEqual(brain.reply("hello"), "Fine.")
        self.assertEqual(mocked.call_count, 2)
        second_payload = mocked.call_args.args[1]
        self.assertNotIn("think", second_payload)

    def test_local_brain_reasoning_only_reply_is_an_error(self):
        settings = Settings(history_turns=0)
        with patch("ai_phone.llm.list_ollama_models", return_value=self.MODELS):
            brain = Brain(settings)
        response = {"message": {"content": "", "thinking": "hmm"}}
        with (
            patch("ai_phone.llm._http_json", return_value=response),
            patch("ai_phone.llm.time.sleep"),
        ):
            with self.assertRaises(RuntimeError) as caught:
                brain.reply("hello")
        self.assertIn("reasoning", str(caught.exception).lower())


class TTSCacheTests(unittest.TestCase):
    def _write(self, directory: Path, name: str) -> Path:
        path = directory / name
        with wave.open(str(path), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(24000)
            handle.writeframes(b"\x00\x00" * 240)
        return path

    def test_put_get_and_eviction(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            cache = TTSCache(tmp_path / "cache", max_files=2)
            sources = tmp_path / "sources"
            sources.mkdir()
            key_a = {"text": "a"}
            key_b = {"text": "b"}
            key_c = {"text": "c"}

            self.assertIsNone(cache.get(key_a))
            cache.put(key_a, self._write(sources, "a.wav"))
            time.sleep(0.03)
            cache.put(key_b, self._write(sources, "b.wav"))
            self.assertIsNotNone(cache.get(key_a))
            time.sleep(0.03)
            cache.put(key_c, self._write(sources, "c.wav"))
            self.assertIsNone(cache.get(key_b))
            self.assertIsNotNone(cache.get(key_a))
            self.assertIsNotNone(cache.get(key_c))
            self.assertEqual(cache.count(), 2)
            cache.clear()
            self.assertEqual(cache.count(), 0)

    def test_key_depends_on_speed_and_mode(self):
        cache = TTSCache(Path(tempfile.gettempdir()) / "unused")
        base = {"v": 1, "text": "hi", "lang": "en", "mode": "tempo", "speed": 0.45}
        self.assertNotEqual(cache.key(base), cache.key({**base, "speed": 0.35}))
        self.assertNotEqual(cache.key(base), cache.key({**base, "mode": "pitch"}))


class SpeakerCacheTests(unittest.TestCase):
    class _FakeSpeaker(Speaker):
        synth_calls = 0

        def _synthesize(self, text, mode="tempo"):
            type(self).synth_calls += 1
            target = self._next_path(".mp3")
            target.write_bytes(b"fake-mp3")
            return target

        def _stretch(self, source, factor, mode):
            target = self._next_path(".wav")
            with wave.open(str(target), "wb") as handle:
                handle.setnchannels(1)
                handle.setsampwidth(2)
                handle.setframerate(24000)
                handle.writeframes(b"\x00\x00" * 240)
            return target

    def test_second_render_hits_cache(self):
        self._FakeSpeaker.synth_calls = 0
        with tempfile.TemporaryDirectory() as tmp:
            settings = Settings(cache_enabled=True, cache_dir=str(Path(tmp) / "cache"), speed=0.45)
            speaker = self._FakeSpeaker(settings)
            try:
                first = speaker.render("Cached sentence.")
                self.assertFalse(speaker.last_cache_hit)
                second = speaker.render("Cached sentence.")
                self.assertTrue(speaker.last_cache_hit)
                self.assertNotEqual(first, second)
                self.assertEqual(self._FakeSpeaker.synth_calls, 1)

                speaker.render("Cached sentence.", speed=0.35)
                self.assertFalse(speaker.last_cache_hit)
                self.assertEqual(self._FakeSpeaker.synth_calls, 2)
            finally:
                speaker.close()

    def test_cache_can_be_disabled(self):
        self._FakeSpeaker.synth_calls = 0
        with tempfile.TemporaryDirectory() as tmp:
            settings = Settings(cache_enabled=False, cache_dir=str(Path(tmp) / "cache"))
            speaker = self._FakeSpeaker(settings)
            try:
                speaker.render("No cache.")
                speaker.render("No cache.")
                self.assertEqual(self._FakeSpeaker.synth_calls, 2)
            finally:
                speaker.close()

    def test_empty_text_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            speaker = Speaker(Settings(cache_enabled=False, cache_dir=tmp))
            try:
                with self.assertRaises(ValueError):
                    speaker.render("   ")
            finally:
                speaker.close()


class EnvFileTests(unittest.TestCase):
    def test_update_preserves_comments_and_appends(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".env"
            path.write_text(
                "# my comment\nOPENAI_API_KEY=sk-test\nAI_PHONE_SPEED=0.45\nAI_PHONE_TTS_MODE=tempo\n",
                encoding="utf-8",
            )
            update_env(
                path,
                {
                    "AI_PHONE_SPEED": 0.5,
                    "AI_PHONE_TTS_MODE": None,
                    "AI_PHONE_MODEL": "gpt-4o-mini",
                },
            )
            text = path.read_text(encoding="utf-8")
            self.assertIn("# my comment", text)
            self.assertIn("OPENAI_API_KEY=sk-test", text)
            self.assertIn("AI_PHONE_SPEED=0.5", text)
            self.assertNotIn("AI_PHONE_TTS_MODE", text)
            self.assertIn("AI_PHONE_MODEL=gpt-4o-mini", text)

            try:
                from dotenv import dotenv_values

                values = dotenv_values(path)
                self.assertEqual(values["AI_PHONE_SPEED"], "0.5")
                self.assertEqual(values["AI_PHONE_MODEL"], "gpt-4o-mini")
                self.assertNotIn("AI_PHONE_TTS_MODE", values)
            except ImportError:
                pass

    def test_special_values_roundtrip_through_dotenv(self):
        prompt = 'Be calm & say "hello"\nSecond line # not a comment'
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".env"
            update_env(path, {"AI_PHONE_SYSTEM_PROMPT": prompt, "EMPTY": ""})
            try:
                from dotenv import dotenv_values

                values = dotenv_values(path)
                self.assertEqual(values["AI_PHONE_SYSTEM_PROMPT"], prompt)
                self.assertEqual(values["EMPTY"], "")
            except ImportError:
                pass
        self.assertTrue(quote_env_value(prompt).startswith('"'))
        self.assertEqual(quote_env_value("simple"), "simple")

    def test_missing_file_is_created(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "new.env"
            update_env(path, {"AI_PHONE_SPEED": "0.4"})
            self.assertIn("AI_PHONE_SPEED=0.4", path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
