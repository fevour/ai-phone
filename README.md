# TalkMe

**A voice assistant that runs with an AI model on your own computer.** TalkMe is
made for conversations through a browser, Bluetooth headset, or smart glasses.
Ask by typing or speaking; TalkMe answers briefly and plays the reply at a pace
you choose.

> **No LLM API key is needed for the main TalkMe app.** It discovers models
> installed in [Ollama](https://ollama.com) and uses one locally. The default
> speaking speed is natural **1×**; choose anything from **0.25× to 4×**.

```text
Type or browser mic ──► speech recognition ──► local Ollama model
                                                   │
Browser / headset ◄── audio player ◄── FFmpeg ◄── gTTS
```

## Start here

1. Install Python, FFmpeg, and Ollama (Windows steps below).
2. Make sure Ollama has a model: `ollama pull qwen3.5:4b`.
3. From the project folder run:

   ```powershell
   .\.venv\Scripts\python.exe main.py --check
   .\.venv\Scripts\python.exe main.py --web
   ```

4. Open **<http://127.0.0.1:7860>** if your browser does not open automatically.
5. Type a message, or press **Talk**, allow microphone access, and speak. Use
   the **Voice** page to change playback speed.

No `.env` file or API key is required to get started. The rest of this guide
covers setup, the browser interface, desktop commands, privacy, and the optional
iPhone paths.

---

## What TalkMe includes

- **Local AI chat:** Uses Ollama models already installed on your computer.
  `Auto` chooses a fast chat model; you can select a different installed model.
- **TalkMe web studio:** Three separate pages—**Chat**, **Voice**, and
  **Setup**—instead of putting every control on one screen.
- **Adjustable voice:** Dedicated **0.25×, 0.5×, 1×, 2×, 3×, and 4×** choices,
  plus a fine-adjustment slider. Speed changes the rendered audio, not just the
  label.
- **Speak or type:** Use the browser microphone or enter a message. Answers are
  displayed as text, can play automatically, and can be replayed, scrubbed, or
  downloaded as WAV.
- **Voice preview:** Hear sample text at your selected speed without asking the
  AI model.
- **Conversation memory:** Follow-up questions can use recent turns. Start a new
  conversation to clear the web session; press `r` in the desktop loop.
- **Headset and device support:** Choose microphone and speaker devices for the
  desktop app.
- **Self-check and settings:** Check dependencies and audio devices, choose the
  model and speech options, and optionally save settings to `.env`.

### A note about “local” and internet access

The **LLM conversation** goes to Ollama on your machine by default and does not
need a key. The default speech services are separate: Google speech recognition
and gTTS require an internet connection. Browser recordings are sent to the
configured speech-recognition backend for transcription. For local speech
recognition, choose Whisper in Setup and install its optional package/model; gTTS
voice synthesis itself remains online. So local LLM use does not automatically
mean the entire speech pipeline is offline.

---

## Windows setup

### 1. Install Python and pair your headset

Use Python 3.9 or newer. Pair a Bluetooth headset or smart glasses through
**Windows Settings → Bluetooth & devices**, then check **Sound settings**.

Windows may show two endpoints for one headset:

| Endpoint | Typical profile | Use |
| --- | --- | --- |
| Headphones | A2DP, output only | Music and high-quality playback |
| Headset | HFP/HSP, microphone + output | Two-way assistant audio |

For hands-free desktop use, select the **Headset** endpoint for both input and
output. You can also use TalkMe's **Setup → Audio devices** page to choose device
indexes.

### 2. Install the project

If you still need a local copy, clone the repository (your GitHub account must
have access) and enter the TalkMe folder:

```powershell
git clone https://github.com/fevour/ai-phone.git TalkMe
cd TalkMe
```

If you already have the project, open PowerShell in its root folder instead.
Create the virtual environment and install TalkMe's Python dependencies:

```powershell
cd path\to\TalkMe
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

If PowerShell says the path is not found, open the repository folder in File
Explorer, right-click its address bar, choose **Copy address**, and use that
path with `cd`.

If you prefer activating the environment first:

```powershell
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

If script activation is blocked, allow it just for the current terminal:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

### 3. Install FFmpeg

FFmpeg is used to prepare and time-stretch speech audio:

```powershell
winget install Gyan.FFmpeg
```

Close and reopen the terminal, then check:

```powershell
ffmpeg -version
ffprobe -version
```

### 4. Install or choose a local model

Install and start [Ollama](https://ollama.com). Its default local address is
`http://127.0.0.1:11434`. In PowerShell:

```powershell
ollama --version
ollama list
```

If you have no chat model yet, download one:

```powershell
ollama pull qwen3.5:4b
```

Ollama's desktop app usually runs the local service for you. If needed, start it
in a terminal with `ollama serve`. When several supported models are installed,
TalkMe's default `AI_PHONE_MODEL=auto` picks a fast chat model (it prefers
`qwen3.5:4b` when available). Change models in **Setup → Installed Ollama
model**.

### 5. Check and start TalkMe

```powershell
.\.venv\Scripts\python.exe main.py --check
.\.venv\Scripts\python.exe main.py --web
```

The web server listens on your computer only by default. Keep the terminal open
while using TalkMe. Press **Ctrl+C** in that terminal to stop it.

---

## Using the web studio

The web studio is the recommended way to use TalkMe. Open
**<http://127.0.0.1:7860>** after running `main.py --web`.

### Chat

- Type a question and press **Ask** or hit **Enter**. Use **Shift+Enter** for a
  new line.
- Press **Talk**, allow microphone access, speak, then press **Stop**. TalkMe
  transcribes the recording and sends the transcript to the local model.
- Replies appear as readable text. With **Auto-play** enabled, the generated
  voice starts when the answer is ready. The inline player lets you pause,
  replay, seek, or download the WAV.
- Ask a follow-up normally; recent turns are included as context. **New
  conversation** clears the current chat memory.

### Voice

Choose one of the six speed buttons or fine-adjust the slider:

| Speed | What to expect |
| ---: | --- |
| **0.25×** | Very slow; longest playback |
| **0.5×** | Slow and deliberate |
| **1×** | Natural playback; default |
| **2×** | Twice as fast; shorter audio |
| **3×** | Fast playback |
| **4×** | Very fast playback; may be harder to understand |

**Tempo** keeps pitch natural. **Pitch** changes the pitch as it changes speed.
**Native** uses Google's slow voice and applies the selected playback speed.
Use **Hear the difference** to preview a sentence before chatting. The preview
and chat responses both use the current Voice settings.

Increasing playback speed makes the **audio shorter**. It does not make the
model generate its answer faster; model response time depends on your computer
and chosen model.

### Setup

- **Local AI:** View the active Ollama model or select another installed model.
- **Audio devices:** Find available microphones and speakers. Selecting a device
  saves its index for future desktop runs.
- **Advanced settings:** Choose speech recognition, edit assistant instructions,
  set answer length and memory, and toggle the speech cache.
- **Save settings to `.env`:** Persist supported non-secret preferences between
  launches. This is optional; current settings take effect immediately.
- **Run self-check:** Check Python packages, FFmpeg, the local model, and audio
  hardware.

### Microphone permissions

Browser microphone access works on `localhost`. If the browser asks for
permission, choose **Allow**. If the microphone does not start, check Windows
microphone privacy settings, make sure no other app is holding the device, or
type your question instead.

---

## Desktop commands

Run these from the project directory. On Windows, use
`\.venv\Scripts\python.exe` instead of `python` if needed.

| Command | What it does |
| --- | --- |
| `python main.py --web` | Start the TalkMe browser studio |
| `python main.py` | Desktop push-to-talk loop: Enter to listen, `r` to reset memory, `q` to quit |
| `python main.py --once` | Listen for one question and exit |
| `python main.py --hotkey` | Wait for the headset media key (optional `keyboard` package) |
| `python main.py --check` | Check Python dependencies, FFmpeg, Ollama, and audio devices |
| `python main.py --list-devices` | Print available audio devices |
| `python main.py --text "Hello there."` | Render and play speech without using the mic or LLM |
| `python main.py --text "Hello there." --speed 2 --save hello.wav` | Save a 2× speech sample as WAV |

Common options:

```powershell
python main.py --text "Take your time." --speed 0.5
python main.py --text "Take your time." --speed 1
python main.py --text "Take your time." --speed 3
python main.py --lang es --model qwen3.5:9b
python main.py --mic Headset --output Headset
```

`--speed` accepts `0.2` to `4.0`. The browser's dedicated presets start at
`0.25×`. For the system-wide headset button, install the optional package with
`python -m pip install keyboard`.

---

## Optional configuration

TalkMe runs without `.env`. To customize defaults, copy the example and edit it:

```powershell
Copy-Item .env.example .env
notepad .env
```

Useful settings:

| Setting | Default | Purpose |
| --- | --- | --- |
| `AI_PHONE_MODEL` | `auto` | Pick a local Ollama model, or use `auto` for discovery |
| `AI_PHONE_SPEED` | `1.0` | Speech playback rate (`0.2`–`4.0`) |
| `AI_PHONE_TTS_MODE` | `tempo` | `tempo`, `pitch`, or `native` voice character |
| `AI_PHONE_LANG` | `en` | Text-to-speech language |
| `AI_PHONE_STT_BACKEND` | `google` | `google`, local `whisper`, or `whisper_api` |
| `AI_PHONE_STT_LANG` | inferred | Speech-recognition language, such as `en-US` |
| `AI_PHONE_MAX_WORDS` | `20` | Maximum answer size before speech cleanup |
| `AI_PHONE_MAX_SECONDS` | `30` | Target maximum spoken duration; `0` disables this budget |
| `AI_PHONE_HISTORY_TURNS` | `4` | Number of previous Q/A turns to remember; `0` disables memory |
| `AI_PHONE_TTS_CACHE` | `1` | Cache rendered speech to avoid regenerating repeated clips |
| `AI_PHONE_INPUT_DEVICE` | system default | Optional microphone device index |
| `AI_PHONE_OUTPUT_DEVICE` | system default | Optional speaker device index |
| `OLLAMA_HOST` | `http://127.0.0.1:11434` | Ollama server address if it is not at the default |

The `AI_PHONE_*` setting names are retained for compatibility with the earlier
project name; the product and interface are TalkMe. See [`.env.example`](.env.example)
for additional microphone, cache, and hotkey options.

To use **local Whisper speech recognition** instead of Google's online service,
install its optional dependency and set `AI_PHONE_STT_BACKEND=whisper`:

```powershell
.\.venv\Scripts\python.exe -m pip install openai-whisper
```

Whisper downloads model weights the first time it runs. This affects speech
recognition only; gTTS voice generation still needs internet access.

### Choosing another model

Install the model in Ollama first, then select it under **Setup**. You can also
set it in `.env`, for example:

```dotenv
AI_PHONE_MODEL=qwen3.5:9b
```

TalkMe also supports an OpenAI-compatible provider when explicitly configured
with `OPENAI_API_KEY` and/or `OPENAI_BASE_URL`. This is optional; local Ollama
is the default and needs no API key.

---

## iPhone and phone-call options

The Python web and desktop apps run on a computer. For iPhone + Bluetooth glasses,
see:

- [`ios/README.md`](ios/README.md) — build a Shortcut or run the Pythonista
  version.
- [`server/START-HERE.md`](server/START-HERE.md) — short setup checklist for the
  Twilio phone-call assistant.
- [`server/README.md`](server/README.md) — full Twilio and cloud deployment
  guide.

These are separate deployment paths, not the local Ollama web app. The iOS
Shortcuts/Pythonista recipes and Twilio call server currently use their own
OpenAI/Twilio configuration and may require API credentials and paid services.
Check their guides before enabling them.

---

## Troubleshooting

| Problem | Try this |
| --- | --- |
| `No local AI model found` | Start the Ollama app or run `ollama serve`; then run `ollama list`. Install a model with `ollama pull qwen3.5:4b`. |
| A selected model is missing | Select **Auto** in Setup or install that exact model in Ollama first. |
| Browser says microphone access is unavailable | Open the local `http://127.0.0.1` address, allow microphone permission, and check Windows privacy settings. |
| `ffmpeg: NOT FOUND` | Install FFmpeg and reopen PowerShell so `PATH` refreshes. |
| No microphone or speaker appears | Run `python main.py --list-devices`; check Bluetooth pairing and Windows Sound settings. |
| Recording is not transcribed | The default Google STT needs internet. Check `AI_PHONE_STT_BACKEND` and `AI_PHONE_STT_LANG`. |
| Speech generation fails | gTTS needs internet access. Check your connection, then try the preview again. |
| Sound plays through the wrong output | Choose the desired device under **Setup → Audio devices**. |
| Answer is too long | Reduce **Answer word limit** in Voice, or lower `AI_PHONE_MAX_WORDS`. |
| Speech sounds too slow | Choose **1×** on the Voice page. Higher multipliers shorten the rendered clip. |

Run the self-check from **Setup** or use `python main.py --check` for more
details.

---

## Privacy and network use

- By default, text conversations go to Ollama on your own machine. No LLM API
  key is sent to TalkMe's browser interface.
- Browser audio is uploaded to the local TalkMe server for transcription. With
  the default Google speech-recognition backend, that service receives the audio.
- gTTS synthesizes voice over the network. The local server holds temporary
  rendered files for playback and removes them when the server exits; session
  history is kept in server memory and expires after one hour.
- The web server binds to `127.0.0.1` by default. Avoid exposing it to a public
  network: it has no login or user accounts.
- Optional remote LLM, iPhone, and Twilio deployments have their own providers,
  credential requirements, and privacy considerations.

---

## Project layout

```text
TalkMe/
├── main.py                  CLI and web launcher
├── ai_phone/                shared settings, audio, STT, local LLM, TTS, memory
├── web/                     Flask API and the TalkMe browser interface
├── ios/                     iPhone Shortcuts and Pythonista guides
├── server/                  optional Twilio call assistant
├── tests/                   unit and web API tests
├── tools/                   audio-device and speed-calibration tools
├── .env.example             optional configuration template
└── pyproject.toml           package metadata and command entry points
```

Run tests with:

```powershell
python -m unittest discover -s tests
python -m unittest discover -s server\tests
```

The original prototype is preserved at
[`docs/prototype_original.py`](docs/prototype_original.py). The development
history and implementation notes are in [`PROJECT.md`](PROJECT.md).
