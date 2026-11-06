# AI PHONE

An ultra-slow voice assistant for Bluetooth headsets and smart glasses. You speak
into the headset mic, an LLM answers in under twenty words, and the reply is
played back at a calibrated 0.30x-0.60x without losing intelligibility.

```
Headset mic -> sounddevice VAD -> SpeechRecognition (STT) -> LLM
                                                              |
Headset speaker <- sounddevice playback <- FFmpeg time-stretch <- gTTS
```

This repository is a working implementation of the plan in [PROJECT.md](PROJECT.md).
The original single-file prototype is preserved in
[docs/prototype_original.py](docs/prototype_original.py).

> **Running on iPhone with Bluetooth glasses?** The Python app below is for a
> computer. You have two iPhone paths:
>
> 1. [ios/README.md](ios/README.md) — free Shortcuts build, plus a Pythonista
>    variant. Both use the glasses' mic and speakers through iOS.
> 2. [server/README.md](server/README.md) — **call a phone number and talk**.
>    Fully hands-free: answer on the glasses, no app, no unlocking. Runs in the
>    cloud and needs no Mac.

---

## Quick start (Windows)

### 1. Pair the headset

1. Windows Settings -> Bluetooth & devices -> **Add device** -> pair the headset.
2. Open **Sound settings** and confirm the headset is selected for both output
   and input.

Windows usually exposes a Bluetooth headset twice:

| Endpoint | Profile | Use it for |
| :--- | :--- | :--- |
| `Headphones` | A2DP (high quality, output only) | music / normal playback |
| `Headset` | HFP/HSP (mic + call-quality output) | **this project** |

Pick the **Headset** endpoint for both input and output. Two-way audio falls back
to mono call quality, which is exactly what a voice assistant needs. Smart
glasses behave like a normal headset.

### 2. Install

```powershell
cd "C:\Users\USER\Downloads\AI PHONE"
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

If PowerShell refuses to run the activation script:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

FFmpeg must be on `PATH` (this machine already has version 9.0.1):

```powershell
winget install Gyan.FFmpeg
# then reopen the terminal
ffmpeg -version
```

### 3. Configure

```powershell
Copy-Item .env.example .env
notepad .env
```

Minimum required value: `OPENAI_API_KEY`. To use a local model with Ollama,
leave `OPENAI_API_KEY=ollama` and set
`OPENAI_BASE_URL=http://localhost:11434/v1`, `AI_PHONE_MODEL=llama3.2`.

### 4. Verify and run

```powershell
python main.py --check          # dependencies, ffmpeg, mic, key
python main.py --list-devices   # find headset indexes
python -m unittest discover -s tests
python main.py --text "The train leaves at half past four."
python main.py                  # interactive loop
```

If the headset is not the Windows default, put its indexes in `.env`:

```dotenv
AI_PHONE_INPUT_DEVICE=3
AI_PHONE_OUTPUT_DEVICE=5
```

`python main.py --mic Headset --output Headset` works too (name fragment match).

---

## Commands

| Command | What it does |
| :--- | :--- |
| `python main.py` | Enter to talk, `q` to quit |
| `python main.py --once` | one question then exit (map this to a button) |
| `python main.py --hotkey` | listen for the headset media key |
| `python main.py --text "..."` | test slow TTS only, no mic or LLM |
| `python main.py --text "..." --save out.wav` | render a slowed WAV for inspection |
| `python main.py --check` | setup self-check |
| `python main.py --list-devices` | audio devices and defaults |
| `python tools/calibrate_speed.py` | A/B the same sentence at six speeds |

Useful overrides: `--speed 0.35`, `--mode pitch`, `--lang es`, `--model gpt-4o-mini`,
`--mic 3`, `--output 5`.

---

## Choosing a speed

Two time-stretch modes are implemented:

| Mode | FFmpeg filter | Result |
| :--- | :--- | :--- |
| `tempo` (default) | `atempo` | Slower, **pitch preserved** — best for understanding |
| `pitch` | `asetrate` + `aresample` | Slower **and deeper** — the classic drawl |
| `native` | none (`gTTS slow=True`) | Google's built-in slow voice; ignores `AI_PHONE_SPEED` |

`atempo` only accepts 0.5-2.0 per instance, so 0.30x becomes
`atempo=0.5,atempo=0.6`. Both modes are pure FFmpeg; pydub's private
`_spawn` API is no longer needed.

Suggested starting points:

- 0.50x — mild, nearly natural
- 0.45x — default, noticeably slower
- 0.40x — clear therapeutic pace
- 0.30x — very slow; use only with short answers

Run `python tools/calibrate_speed.py`, pick the winner, and copy the printed
`AI_PHONE_SPEED` / `AI_PHONE_TTS_MODE` lines into `.env`.

### Why answers are capped at 20 words

Slow playback multiplies duration: a 10-second sentence at 0.40x takes 25
seconds. The system prompt plus a sentence-aware trim in `ai_phone/llm.py` keep
each turn short on purpose.

---

## Headset button trigger

Most Bluetooth headsets send the standard **play/pause media** key.

```powershell
pip install keyboard
python main.py --hotkey
```

Caveats:

- The button may also toggle Spotify or a browser tab. Close other media apps.
- On some systems the `keyboard` package needs an elevated terminal.
- Some headsets send a vendor-specific key. Run
  `python -c "import keyboard; keyboard.hook(print); keyboard.wait()"`,
  press the button, and copy the reported name into `AI_PHONE_HOTKEY`.

For a button that launches a script instead, bind this to it:

```powershell
python main.py --once
```

---

## Troubleshooting

| Symptom | Fix |
| :--- | :--- |
| `ffmpeg: NOT FOUND` | Install FFmpeg and **reopen** the terminal so `PATH` refreshes. |
| `PortAudio could not enumerate devices` | Reinstall `sounddevice>=0.4.6`; check Windows microphone privacy settings. |
| `[mic] no speech detected` | Wrong input device, muted mic, or headset in A2DP mode. Run `--list-devices`. |
| Speech cuts off at the start | Speak after the `Listening` line; the noise calibration runs first. |
| `[stt] recognition service unavailable` | Google STT needs internet. Try `AI_PHONE_STT_BACKEND=whisper_api` with your OpenAI key. |
| `gTTS failed after 3 attempts` | gTTS needs internet; check proxy/firewall. |
| Playback goes to laptop speakers | Set `AI_PHONE_OUTPUT_DEVICE` to the headset index. |
| Echo / feedback | Use the headset mic and speakers, not laptop speakers; keep the headset in HFP mode. |
| Answer is cut mid-sentence | Increase `AI_PHONE_MAX_WORDS` or relax the system prompt in `.env`. |

---

## Project layout

```
AI PHONE/
├── main.py                     CLI and interactive loop
├── ai_phone/
│   ├── config.py               .env / environment settings
│   ├── audio.py                device listing, playback, ffmpeg paths
│   ├── stt.py                  VAD microphone capture + transcription
│   ├── llm.py                  chat client + speech-friendly text cleanup
│   └── tts.py                  gTTS -> ffmpeg time-stretch -> playback
├── tools/
│   ├── list_devices.py         device table
│   └── calibrate_speed.py      speed A/B tester
├── ios/                        iPhone deployment (Shortcuts + Pythonista)
│   ├── README.md               exact build steps
│   ├── pythonista_assistant.py full iPhone script
│   ├── system_prompt.txt
│   └── openai_request.json
├── server/                     hands-free call assistant (Twilio + OpenAI)
│   ├── app.py                  Flask webhook, TwiML, slow speech
│   ├── tests/test_app.py       TwiML, escaping, silence, signature tests
│   ├── START-HERE.md           one-page setup checklist
│   └── README.md               setup, costs, tuning, troubleshooting
├── render.yaml                 one-click cloud deploy (repo root)
├── tests/test_pipeline.py      unit tests for speed math and text trimming
├── docs/prototype_original.py  original v0 script
├── pyproject.toml              packaging, ruff config, ai-phone entry point
├── PROJECT.md                  plan, phases, execution log
├── requirements.txt
├── .env.example
└── run.ps1                     venv-aware launcher
```

## Design notes

- **sounddevice instead of PyAudio.** SpeechRecognition's `Microphone` requires
  PyAudio, which has no reliable wheels on Python 3.14. sounddevice ships
  PortAudio, supports device selection, and lets the VAD run on raw blocks.
- **FFmpeg instead of pydub playback.** pydub playback needs `simpleaudio` or an
  external player anyway; calling FFmpeg directly is one fewer layer and gives
  correct tempo stretching.
- **Barge-in is intentionally not implemented.** The mic is closed while the
  assistant speaks, which prevents the headset from transcribing its own answer.
- **Lazy clients.** `--text` and `--list-devices` work without an API key; the
  LLM client is only constructed on the first real question.
