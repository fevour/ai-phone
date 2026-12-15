# TalkMe

A calm, adjustable-speed voice assistant for Bluetooth headsets, smart glasses,
and your browser. You speak or type, an AI model **already on your computer** (via
Ollama — no API key needed) answers in under twenty words, and the reply is
played back at 0.25×–4×, with 1× natural playback as the default.

```
Headset mic -> sounddevice VAD -> SpeechRecognition (STT) -> local model (Ollama)
                                                                    |
Headset speaker <- sounddevice playback <- FFmpeg time-stretch <- gTTS
```

The web studio (`python main.py --web`) wraps the same pipeline in a warm,
open browser interface: conversation, voice preview, local model picker, audio
devices, and setup controls — all running on your machine.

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

### 3. Local AI model (no API keys)

TalkMe automatically uses the models already installed in
[Ollama](https://ollama.com) on this machine. Just make sure Ollama is running
(`ollama serve`, or the desktop app) and has at least one model:

```powershell
ollama list                 # see installed models
ollama pull qwen3.5:4b      # only if you have none yet
```

With `AI_PHONE_MODEL=auto` (the default), TalkMe picks the best fast chat model
it finds — preferring `qwen3.5:4b`, then other Qwen/Gemma models, skipping
vision/coder models. You can also choose a specific model in the web UI or set
`AI_PHONE_MODEL=qwen3.5:9b` in `.env`. No `.env` file is required to start.

Optional: set `OLLAMA_HOST` if Ollama runs somewhere other than
`http://127.0.0.1:11434`. A remote OpenAI-compatible provider is still
supported if you explicitly set `OPENAI_API_KEY` / `OPENAI_BASE_URL`.

### 4. Verify and run

```powershell
python main.py --check          # dependencies, ffmpeg, mic, local model
python main.py --web            # open the TalkMe studio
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

## TalkMe web studio

A local browser interface that wraps the whole pipeline with a warm, open
editorial layout — paper tones, terracotta ink, no boxed dashboards. It uses the
same `ai_phone` package, so settings, speech cleanup, memory, and caching are
shared with the desktop CLI, and chat runs against your local Ollama model.

```powershell
python main.py --web                # opens http://127.0.0.1:7860
python -m web.app --no-browser      # same, without opening a tab
python -m web.app --port 8000       # another port
```

What's inside:

- **Conversation** — type or press **Talk** to record with the browser mic. Each
  answer appears as large serif text, rendered to slowed speech by the backend,
  and plays inline (auto-play toggle, seek line, WAV download). Follow-up
  questions keep the last few turns of context.
- **Voice & pace** — dedicated speed choices (0.25×, 0.5×, 1×, 2×, 3×, 4×),
  time-stretch mode (tempo / pitch / native), language, max words, and the live
  spoken-time budget.
- **Hear a sentence first** — preview any line at the current speed/mode without
  calling the model.
- **Model & setup** — status of your local Ollama model, picker for installed
  models (or Auto), STT backend, system prompt, memory turns, and cache;
  **Save to .env** writes non-secret `AI_PHONE_*` keys back to `.env`.
- **Audio devices** — list PortAudio inputs/outputs and save a default mic or
  speaker for the desktop app to `.env`.
- **Self-check** — dependency, FFmpeg, local model, and device checks in a warm
  modal sheet.

Backend JSON API (all under `/api`, same origin):

| Method | Path | Purpose |
| :--- | :--- | :--- |
| `GET` | `/api/status` | Service summary, local model/provider, installed models |
| `GET` / `PUT` | `/api/settings` | Read/update runtime settings; `persist: true` writes `.env` |
| `POST` | `/api/chat` | `{message, session_id?, speak?}` → answer + slowed audio URL |
| `POST` | `/api/speak` | `{text, speed?, mode?}` → render preview audio |
| `POST` | `/api/transcribe` | Multipart `audio` upload → transcript (FFmpeg → STT) |
| `GET` | `/api/audio/<id>` | Stream a rendered WAV |
| `GET` / `POST` | `/api/history` / `/api/reset` | Inspect/clear session memory |
| `GET` | `/api/devices` | Audio devices and system defaults |
| `GET` | `/api/check` | Structured setup checks |

Notes:

- The server binds to `127.0.0.1` by default. Use `--host 0.0.0.0` only on a
  trusted network; there is no login.
- Browser microphone capture (`getUserMedia`) works on `localhost`. If you open
  the UI from another device over LAN, browsers require HTTPS for mic access.
- No API key is needed or sent to the browser: chat goes to your local Ollama
  model by default. `PUT /api/settings` only accepts non-secret fields. Chat and
  transcription audio stay in memory/temp files with a one-hour TTL.
- If Ollama is not running, the page shows a warm offline notice; start Ollama
  and reload.

---

## Commands

| Command | What it does |
| :--- | :--- |
| `python main.py` | Enter to talk, `r` resets memory, `q` to quit |
| `python main.py --web` | launch the browser studio (default port 7860) |
| `python main.py --once` | one question then exit (map this to a button) |
| `python main.py --hotkey` | listen for the headset media key |
| `python main.py --text "..."` | test slow TTS only, no mic or LLM |
| `python main.py --text "..." --save out.wav` | render a slowed WAV for inspection |
| `python main.py --check` | setup self-check |
| `python main.py --list-devices` | audio devices and defaults |
| `python tools/calibrate_speed.py` | A/B the same sentence at six speeds |

Useful overrides: `--speed 0.5`, `--mode pitch`, `--lang es`, `--model qwen3.5:9b`,
`--mic 3`, `--output 5`.

---

## Choosing a speed

Three time-stretch modes are implemented:

| Mode | FFmpeg filter | Result |
| :--- | :--- | :--- |
| `tempo` (default) | `atempo` | Slower, **pitch preserved** — best for understanding |
| `pitch` | `asetrate` + `aresample` | Slower **and deeper** — the classic drawl |
| `native` | FFmpeg tempo | Google's built-in slow voice, with the selected playback speed applied |

`atempo` only accepts 0.5-2.0 per instance, so 0.25× becomes
`atempo=0.5,atempo=0.5`, and 4× becomes `atempo=2,atempo=2`. Slower and faster playback both use FFmpeg; pydub's private
`_spawn` API is no longer needed.

Suggested starting points:

- 0.25× — very slow
- 0.50× — slow and deliberate
- 1× — natural speed (default)
- 2×, 3×, or 4× — faster playback; shortens the spoken audio proportionally

Run `python tools/calibrate_speed.py`, pick the winner, and copy the printed
`AI_PHONE_SPEED` / `AI_PHONE_TTS_MODE` lines into `.env`.

### Why answers are capped at 20 words

Slow playback multiplies duration: a 10-second sentence at 0.40x takes 25
seconds. The system prompt plus a sentence-aware trim in `ai_phone/llm.py` keep
each turn short on purpose. A spoken-time budget (`AI_PHONE_MAX_SECONDS`,
default 30 s) tightens the word cap further at very slow speeds — at 0.20x,
20 words would take about 40 seconds, so the cap drops to 15.

### Conversation memory, caching, and cleaner speech

- **Memory** (`ai_phone/memory.py`): the last `AI_PHONE_HISTORY_TURNS` Q/A pairs
  are replayed to the LLM, bounded by `AI_PHONE_HISTORY_WORDS`. Follow-ups like
  "what about tomorrow?" now work in the CLI, web studio, and Twilio calls.
  Type `r` in the CLI loop (or **New chat** in the web UI) to clear it.
- **TTS cache** (`ai_phone/tts.py`): rendered WAVs are cached on disk by
  (text, language, mode, speed), so replaying an answer or preview is instant.
  Disable with `AI_PHONE_TTS_CACHE=0`; change the folder with
  `AI_PHONE_CACHE_DIR`.
- **Speech cleanup**: markdown links keep their label, bare URLs and emoji are
  dropped, and symbols/abbreviations are spoken (`50%` → "50 percent",
  `e.g.` → "for example", `Dr.` → "Doctor", `&` → "and").
- **STT fix**: SpeechRecognition 3.17 renamed `recognize_whisper_api` to
  `recognize_openai`; `AI_PHONE_STT_BACKEND=whisper_api` now works with both
  old and new versions.
- **Media transcription**: uploaded browser recordings (WebM/OGG/MP4) are
  converted to 16 kHz mono WAV with FFmpeg before transcription.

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
| `No local AI model found` | Start Ollama (`ollama serve`) and pull a model (`ollama pull qwen3.5:4b`). |
| Model only returns reasoning / empty answer | Pick a smaller non-thinking model such as `qwen3.5:4b` in the web UI. |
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
TalkMe/
├── main.py                     CLI, interactive loop, --web launcher
├── ai_phone/
│   ├── config.py               .env / environment settings + word budget
│   ├── audio.py                device listing, playback, ffmpeg paths
│   ├── stt.py                  VAD mic capture + transcription (+ media uploads)
│   ├── llm.py                  chat client, memory replay, speech-friendly cleanup
│   ├── memory.py               bounded multi-turn conversation window
│   ├── tts.py                  gTTS -> ffmpeg time-stretch -> playback + disk cache
│   ├── diagnostics.py          structured setup checks (CLI + web)
│   └── envfile.py              safe .env writer for the web studio
├── web/                        TalkMe browser studio (Flask JSON API + static frontend)
│   ├── app.py                  API: chat, speak, transcribe, settings, devices, check
│   └── static/                 index.html, style.css, app.js, favicon.svg
├── tools/
│   ├── list_devices.py         device table
│   └── calibrate_speed.py      speed A/B tester
├── ios/                        iPhone deployment (Shortcuts + Pythonista)
│   ├── README.md               exact build steps
│   ├── pythonista_assistant.py full iPhone script
│   ├── system_prompt.txt
│   └── openai_request.json
├── server/                     hands-free call assistant (Twilio + OpenAI)
│   ├── app.py                  Flask webhook, TwiML, slow speech, call memory
│   ├── tests/test_app.py       TwiML, escaping, silence, history, signature tests
│   ├── START-HERE.md           one-page setup checklist
│   └── README.md               setup, costs, tuning, troubleshooting
├── render.yaml                 one-click cloud deploy (repo root)
├── tests/
│   ├── test_pipeline.py        speed math, text trimming, assistant flow
│   ├── test_improvements.py    memory, budget, cleanup, cache, .env writer
│   └── test_web.py             web API tests with fake brain/speaker/transcriber
├── docs/prototype_original.py  original v0 script
├── pyproject.toml              packaging, ruff config, ai-phone entry point
├── PROJECT.md                  plan, phases, execution log
├── requirements.txt
├── .env.example
└── run.ps1                     venv-aware launcher
```

## Design notes

- **Local-first brain.** `ai_phone/llm.py` discovers installed Ollama models,
  auto-picks a fast chat model when `model=auto`, and talks to `/api/chat` with
  `think: false` so reasoning models answer directly instead of hiding their
  reply in a thinking block. Remote OpenAI-compatible providers still work if
  configured explicitly.
- **TalkMe web studio uses the same core.** `web/app.py` imports `ai_phone`
  directly and exposes it as JSON. Tests inject fake brain/speaker/transcriber
  factories, so the API is fully tested without a microphone, model, or network.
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
- **TTS failure never hides the text.** The web chat endpoint still returns the
  answer with `audio_error` when gTTS/FFmpeg fails, so the UI can show the text.
- **State stays bounded.** Sessions expire after 1 hour, rendered clips are
  capped at 60 files, and the TTS cache evicts least-recently-used WAVs (200 by
  default).
