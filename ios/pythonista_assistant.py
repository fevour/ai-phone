#!python3
"""AI PHONE - ultra-slow assistant for iPhone + Bluetooth glasses.

Runs inside Pythonista 3 (App Store). Copy this file into Pythonista and tap Run.
The script uses iOS speech recognition (glasses microphone) and Apple's
AVSpeechSynthesizer (glasses speaker), so no server or FFmpeg is involved.

First run asks for an OpenAI API key and stores it in the iOS keychain.
Tune SPEECH_RATE near the top: 0.0 is the slowest, 0.5 is Apple's default.
"""

import re
import time

import keychain
import requests
import speech
from objc_util import ObjCClass

API_URL = "https://api.openai.com/v1/chat/completions"
MODEL = "gpt-4o-mini"
SYSTEM_PROMPT = (
    "You are a calm, patient voice assistant speaking through smart glasses "
    "to someone who needs extra time to process speech. "
    "Reply in at most two short sentences and under twenty words total. "
    "Use plain spoken English, short clauses, and common words. "
    "Never use markdown, lists, emoji, or code. "
    "If the question is unclear, ask one short clarifying question."
)
SPEECH_RATE = 0.38  # 0.0 slowest ... 0.5 Apple default ... 1.0 fastest
VOICE_LANGUAGE = "en-US"
MAX_WORDS = 24
MAX_TOKENS = 80

AVSpeechSynthesizer = ObjCClass("AVSpeechSynthesizer")
AVSpeechUtterance = ObjCClass("AVSpeechUtterance")
AVSpeechSynthesisVoice = ObjCClass("AVSpeechSynthesisVoice")

_SYNTH = AVSpeechSynthesizer.new()


def get_api_key():
    """Read the key from the iOS keychain, asking once on first run."""
    key = keychain.get_password("ai_phone", "openai")
    if key:
        return key

    import dialogs

    try:
        key = dialogs.input_alert(
            "OpenAI API key",
            "Stored in the iOS keychain and only sent to api.openai.com.",
            "",
            "Save",
        )
    except KeyboardInterrupt:
        return None

    key = (key or "").strip()
    if key:
        keychain.set_password("ai_phone", "openai", key)
    return key or None


def ask(question, key):
    payload = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": question},
        ],
        "temperature": 0.4,
        "max_tokens": MAX_TOKENS,
    }
    response = requests.post(
        API_URL,
        headers={
            "Authorization": "Bearer " + key,
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=30,
    )
    if response.status_code != 200:
        try:
            detail = response.json()["error"]["message"]
        except Exception:
            detail = response.text[:140]
        raise RuntimeError(f"API {response.status_code}: {detail}")

    data = response.json()
    return clean_for_speech(data["choices"][0]["message"]["content"])


def clean_for_speech(text):
    text = re.sub(r"[*_`#>\[\]]+", "", text or "")
    text = re.sub(r"\s+", " ", text).strip()
    words = text.split()
    if MAX_WORDS and len(words) > MAX_WORDS:
        text = " ".join(words[:MAX_WORDS]).rstrip(",;:- ") + "."
    return text


def speak(text):
    utterance = AVSpeechUtterance.speechUtteranceWithString_(text)
    utterance.rate = SPEECH_RATE
    voice = AVSpeechSynthesisVoice.voiceWithLanguage_(VOICE_LANGUAGE)
    if voice:
        utterance.voice = voice
    _SYNTH.speakUtterance_(utterance)
    while _is_speaking():
        time.sleep(0.1)


def _is_speaking():
    for attribute in ("speaking", "isSpeaking"):
        try:
            value = getattr(_SYNTH, attribute)
            return bool(value() if callable(value) else value)
        except Exception:
            continue
    return False


def main():
    key = get_api_key()
    if not key:
        print("No API key entered. Stopping.")
        return

    print("AI PHONE ready. Tap Run again for another question.")
    print("Speak after 'Listening...'. Stop with Pythonista's stop button.\n")

    while True:
        print("Listening...")
        try:
            question = speech.recognize(language=VOICE_LANGUAGE)
        except KeyboardInterrupt:
            break
        except Exception as exc:
            print("Speech error:", exc)
            break

        if not question:
            print("I did not catch that. Try again.\n")
            continue

        print("You:", question)
        try:
            answer = ask(question, key)
        except Exception as exc:
            print("Error:", exc)
            speak("Sorry, I could not reach the assistant.")
            continue

        print("AI :", answer, "\n")
        speak(answer)


if __name__ == "__main__":
    main()
