#!/usr/bin/env python3
"""Original v0 prototype, kept for reference. Superseded by ai_phone/ and main.py.

Known limits of this version (fixed in the package):
  * ``AudioSegment._spawn`` is a private pydub API.
  * Resampling the MP3 frame rate lowers pitch as well as tempo.
  * It always uses the default devices, so a paired headset is not guaranteed.
  * It records indefinitely while waiting for speech (no timeout).
  * It is single-shot: no loop, no button trigger, no cleanup of temp.mp3.
"""

import os

import speech_recognition as sr
from gtts import gTTS
from openai import OpenAI
from pydub import AudioSegment
from pydub.playback import play

client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY"))


def capture_audio():
    recognizer = sr.Recognizer()
    with sr.Microphone() as source:
        print("\n[Listening...]")
        recognizer.adjust_for_ambient_noise(source, duration=1)
        audio = recognizer.listen(source)
    try:
        return recognizer.recognize_google(audio)
    except Exception:
        return None


def fetch_ai_response(prompt):
    res = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[
            {
                "role": "system",
                "content": "You are a ultra-concise voice assistant. Answer in under 20 words.",
            },
            {"role": "user", "content": prompt},
        ],
    )
    return res.choices[0].message.content


def speak_slow(text, speed_factor=0.45):
    tts = gTTS(text=text, lang="en", slow=False)
    tts.save("temp.mp3")

    sound = AudioSegment.from_file("temp.mp3")
    slow_sound = sound._spawn(
        sound.raw_data,
        overrides={"frame_rate": int(sound.frame_rate * speed_factor)},
    ).set_frame_rate(sound.frame_rate)

    play(slow_sound)


if __name__ == "__main__":
    query = capture_audio()
    if query:
        print(f"User: {query}")
        ans = fetch_ai_response(query)
        print(f"AI: {ans}")
        speak_slow(ans, speed_factor=0.45)
