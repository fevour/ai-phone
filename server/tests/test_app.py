import logging
import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app as server  # noqa: E402

logging.disable(logging.CRITICAL)


def make_client(**overrides):
    cfg = server.Config(openai_key="test-key", **overrides)
    return server.create_app(cfg).test_client(), cfg


class VoiceTests(unittest.TestCase):
    def test_greeting_asks_for_speech(self):
        client, _ = make_client()
        response = client.post("/voice")
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertIn('input="speech"', body)
        self.assertIn("/answer?n=1", body)
        self.assertIn("Ask your question now", body)
        ET.fromstring(body)  # must be well-formed XML

    def test_health_and_index(self):
        client, _ = make_client()
        self.assertEqual(client.get("/health").get_json(), {"ok": True})
        self.assertEqual(client.get("/").get_json()["service"], "ai-phone-call")


class AnswerTests(unittest.TestCase):
    def test_answer_is_slow_and_asks_again(self):
        client, _ = make_client()
        with patch.object(server, "ask_llm", return_value="It is four o'clock.") as llm:
            response = client.post("/answer?n=1", data={"SpeechResult": "what time is it"})
        body = response.get_data(as_text=True)
        llm.assert_called_once()
        self.assertIn("It is four o'clock.", body)
        self.assertIn('<prosody rate="65%">', body)
        self.assertIn("/answer?n=2", body)
        ET.fromstring(body)

    def test_question_is_passed_through_untouched(self):
        client, _ = make_client()
        with patch.object(server, "ask_llm", return_value="Fine.") as llm:
            client.post("/answer?n=3", data={"SpeechResult": "hello"})
        self.assertEqual(llm.call_args.args[0], "hello")

    def test_markup_in_the_answer_is_escaped(self):
        client, _ = make_client()
        with patch.object(server, "ask_llm", return_value="Use <b>salt</b> & pepper"):
            body = client.post("/answer", data={"SpeechResult": "how"}).get_data(as_text=True)
        self.assertNotIn("<b>", body)
        self.assertIn("&lt;b&gt;", body)
        self.assertIn("&amp;", body)
        root = ET.fromstring(body)
        self.assertIn("salt", "".join(root.itertext()))

    def test_silence_does_not_call_the_llm(self):
        client, _ = make_client()
        with patch.object(server, "ask_llm") as llm:
            body = client.post("/answer?n=1", data={"SpeechResult": ""}).get_data(as_text=True)
        llm.assert_not_called()
        self.assertIn("did not hear", body)
        self.assertIn("/answer?n=1", body)

    def test_goodbye_hangs_up_without_calling_the_llm(self):
        client, _ = make_client()
        with patch.object(server, "ask_llm") as llm:
            body = client.post("/answer", data={"SpeechResult": "Goodbye."}).get_data(as_text=True)
        llm.assert_not_called()
        self.assertIn("<Hangup/>", body)

    def test_llm_failure_keeps_the_call_alive(self):
        client, _ = make_client()
        with patch.object(server, "ask_llm", side_effect=server.AssistantError("down")):
            body = client.post("/answer?n=2", data={"SpeechResult": "how"}).get_data(as_text=True)
        self.assertIn("could not reach the assistant", body)
        self.assertIn("/answer?n=3", body)
        self.assertNotIn("<Hangup/>", body)

    def test_turn_limit_ends_the_call(self):
        client, _ = make_client(max_turns=5)
        body = client.post("/answer?n=6", data={"SpeechResult": "hi"}).get_data(as_text=True)
        self.assertIn("<Hangup/>", body)


class SecurityTests(unittest.TestCase):
    def test_unsigned_request_is_rejected_when_token_is_set(self):
        client, _ = make_client(auth_token="secret")
        self.assertEqual(client.post("/voice").status_code, 403)
        self.assertEqual(
            client.post("/answer", data={"SpeechResult": "hi"}).status_code, 403
        )

    def test_unsigned_request_allowed_for_local_testing(self):
        client, _ = make_client(auth_token="secret", allow_unsigned=True)
        self.assertEqual(client.post("/answer", data={"SpeechResult": "hi"}).status_code, 200)

    def test_correctly_signed_request_is_accepted(self):
        from twilio.request_validator import RequestValidator

        client, _ = make_client(auth_token="secret")
        url = "http://localhost/voice"
        params = {"CallSid": "CA123", "From": "+15551234567", "CallStatus": "ringing"}
        signature = RequestValidator("secret").compute_signature(url, params)
        response = client.post(
            "/voice", data=params, headers={"X-Twilio-Signature": signature}
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn('input="speech"', response.get_data(as_text=True))

    def test_public_url_is_used_for_actions(self):
        client, _ = make_client(public_base_url="https://example.com/")
        body = client.post("/voice").get_data(as_text=True)
        self.assertIn("https://example.com/answer?n=1", body)


class TextTests(unittest.TestCase):
    def test_clean_removes_markdown(self):
        self.assertEqual(server.clean_for_speech("- **Hello** `world`"), "Hello world")

    def test_clean_trims_to_max_words(self):
        long = " ".join(f"w{i}" for i in range(40))
        result = server.clean_for_speech(long, 5)
        self.assertEqual(result, "w0 w1 w2 w3 w4.")

    def test_goodbye_detection(self):
        self.assertTrue(server.is_goodbye("That's all."))
        self.assertTrue(server.is_goodbye("Bye"))
        self.assertFalse(server.is_goodbye("What is the time?"))


if __name__ == "__main__":
    unittest.main()
