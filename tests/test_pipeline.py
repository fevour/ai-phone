"""Fast unit tests for logic that does not need a microphone or network.

Run with:  python -m unittest discover -s tests
"""

import unittest

from ai_phone.config import Settings
from ai_phone.llm import clean_for_speech
from ai_phone.tts import atempo_chain


def _product(chain: str) -> float:
    total = 1.0
    for part in chain.split(","):
        total *= float(part.split("=")[1])
    return total


class AtempoChainTests(unittest.TestCase):
    def test_chain_reaches_requested_factor(self):
        for factor in (0.2, 0.25, 0.3, 0.4, 0.5, 0.6, 1.0, 2.0, 3.0, 4.0):
            with self.subTest(factor=factor):
                self.assertAlmostEqual(_product(atempo_chain(factor)), factor, places=3)

    def test_every_stage_is_within_ffmpeg_range(self):
        for factor in (0.2, 0.25, 0.3, 0.45, 1.0, 2.0, 3.0, 4.0):
            for part in atempo_chain(factor).split(","):
                value = float(part.split("=")[1])
                self.assertGreaterEqual(value, 0.5)
                self.assertLessEqual(value, 2.0)

    def test_non_positive_factor_is_rejected(self):
        with self.assertRaises(ValueError):
            atempo_chain(0)

    def test_speeds_above_supported_range_are_rejected(self):
        with self.assertRaises(ValueError):
            atempo_chain(4.1)


class CleanForSpeechTests(unittest.TestCase):
    def test_markdown_is_removed(self):
        self.assertEqual(clean_for_speech("**Hello** `world`", 20), "Hello world")

    def test_list_markers_are_removed(self):
        self.assertEqual(
            clean_for_speech("- Step one: sit down.\n- Step two: breathe.", 20),
            "Step one: sit down. Step two: breathe.",
        )

    def test_word_cap_keeps_partial_sentence(self):
        text = (
            "Hello! Here is a much longer answer that should be trimmed to twenty "
            "words exactly so the slow voice does not ramble on forever."
        )
        result = clean_for_speech(text, 20)
        self.assertLessEqual(len(result.split()), 20)
        self.assertGreater(len(result.split()), 1)
        self.assertTrue(result.startswith("Hello!"))

    def test_short_answer_is_untouched(self):
        self.assertEqual(clean_for_speech("The bus leaves at four.", 20), "The bus leaves at four.")


class SettingsTests(unittest.TestCase):
    def test_speed_is_clamped(self):
        self.assertEqual(Settings(speed=0.01).speed, 0.2)
        self.assertEqual(Settings(speed=5).speed, 4.0)
        self.assertEqual(Settings().speed, 1.0)

    def test_unknown_mode_falls_back_to_tempo(self):
        self.assertEqual(Settings(tts_mode="warp").tts_mode, "tempo")

    def test_native_mode_is_allowed(self):
        self.assertEqual(Settings(tts_mode="native").tts_mode, "native")


class AssistantFlowTests(unittest.TestCase):
    def test_one_question_reaches_every_stage(self):
        from main import Assistant

        assistant = Assistant(Settings())
        assistant.speaker.close()
        events = []

        class FakeListener:
            def listen(self, prompt="Listening"):
                events.append("listen")
                return object()

        class FakeTranscriber:
            def transcribe(self, captured):
                events.append("stt")
                return "what time is it"

        class FakeBrain:
            def reply(self, question):
                events.append(("llm", question))
                return "It is four o'clock."

        class FakeSpeaker:
            def speak(self, text, speed=None):
                events.append(("tts", text))

            def close(self):
                pass

        assistant.listener = FakeListener()
        assistant.transcriber = FakeTranscriber()
        assistant._brain = FakeBrain()
        assistant.speaker = FakeSpeaker()

        self.assertTrue(assistant.ask_once())
        self.assertEqual(
            events,
            ["listen", "stt", ("llm", "what time is it"), ("tts", "It is four o'clock.")],
        )

    def test_silence_is_not_sent_to_the_llm(self):
        from main import Assistant

        assistant = Assistant(Settings())
        assistant.speaker.close()

        class SilentListener:
            def listen(self, prompt="Listening"):
                return None

        class ExplodingBrain:
            def reply(self, question):
                raise AssertionError("the LLM must not be called on silence")

        assistant.listener = SilentListener()
        assistant._brain = ExplodingBrain()
        self.assertFalse(assistant.ask_once())


if __name__ == "__main__":
    unittest.main()
