# Ultra-Slow Voice AI Assistant (Bluetooth Headset / Smart Glasses)

**Workspace doc — living plan and execution log.**
Status as of 2026-12-15 (v0.4): the app is now **TalkMe**. The web studio has a
warm, open editorial redesign (paper/terracotta palette, no card boxes, custom
SVG illustration and favicon) and chat runs against the user's local Ollama
models automatically — no API keys required. Conversation memory, spoken-time
word budgets, TTS caching, speech cleanup, and per-call Twilio memory from v0.2
carry forward.

---

## 1. System Architecture

```
[ Headset mic (HFP) ]
        │  sounddevice stream, 16 kHz mono
        ▼
[ VAD capture ] ──► [ STT: Google / Whisper ] ──► [ LLM: OpenAI / Ollama ]
                                                            │  <= 20 words
                                                            ▼
[ Headset speaker ] ◄── sounddevice ◄── [ FFmpeg time-stretch ] ◄── [ gTTS ]
                                          0.25x - 4.0x, pitch preserved (1x default)
```

On iPhone the same pipeline uses native APIs instead of Python:

```
[ Glasses mic ] ──► [ iOS dictation / Pythonista speech ] ──► [ OpenAI API ]
                                                                    │
[ Glasses speaker ] ◄── [ AVSpeechSynthesizer rate 0.35 ] ◄─────────┘
```

Two deliberate changes from the first sketch:

1. Capture, playback, and stretching all use explicit device indexes so the
   paired headset is actually used (the prototype only used Windows defaults).
2. Slowing happens in FFmpeg (`atempo`), not by resampling the MP3. Pitch stays
   natural, which matters for intelligibility.

---

## 2. Tech Stack & Dependencies

| Component | Tool / Library | Role | Status |
| :--- | :--- | :--- | :--- |
| **Input / STT** | `sounddevice` + `SpeechRecognition` | Headset mic capture with VAD; Google STT (Whisper optional) | Done |
| **Brain (LLM)** | `openai` SDK (OpenAI or Ollama `/v1`) | Short, spoken-style answers | Done |
| **Audio Engine** | `gTTS` + FFmpeg + `sounddevice`/`soundfile` | Synthesize, time-stretch, play on the headset | Done |
| **Environment** | Python 3.9+ / FFmpeg | Runtime and audio processing | Verified on Python 3.14.2 / FFmpeg 9.0.1 |

`pydub` was removed: its private `_spawn` API is fragile and its playback path
still shells out to FFmpeg. Both `tempo` and `pitch` modes are now FFmpeg filter
chains (see `ai_phone/tts.py`).

---

## 3. Step-by-Step Implementation Protocol

### Phase 1: Local Environment Setup
- [ ] Pair Bluetooth device with system input/output. *(manual, on your machine)*
- [x] Verify `ffmpeg` and Python dependencies installed. *(FFmpeg 9.0.1, Python 3.14.2)*
- [x] Set API environment variables. *(template in `.env.example`)*
- [x] Add a setup self-check: `python main.py --check`.

### Phase 2: TTS & Speed Calibration
- [x] Implement standard native slow TTS (`gTTS(slow=True)`) —
      `AI_PHONE_TTS_MODE=native`.
- [x] Implement time-stretching tempo scaling (`0.50x`, `0.40x`, `0.30x`).
- [x] Implement a pitch-dropping variant matching the original prototype.
- [x] Add `tools/calibrate_speed.py` for A/B comparison.
- [ ] Calibrate speed factor to user preference. *(needs listening test)*
- [ ] Confirm headset volume/echo behaviour in HFP mode. *(needs hardware)*

### Phase 3: Speech Input & Integration Pipeline
- [x] Implement mic stream capture with ambient noise adjustment.
      *(0.8 s calibration, hysteresis VAD, 0.9 s end-of-speech, pre-roll buffer)*
- [x] Feed recognized text into LLM system prompt.
- [x] Enforce a 20-word / two-sentence cap so slow playback stays bearable.
- [x] Test end-to-end question-to-slow-speech output loop.
      *(code path complete; live test needs mic + API key)*

### Phase 4: Hardware Triggers & Portability
- [x] Map Bluetooth media key / button to trigger listening
      (`python main.py --hotkey`, optional `keyboard` package).
- [x] Provide `python main.py --once` for external button bindings.
- [x] Port to iPhone: free Shortcuts build plus a Pythonista script in
      [`ios/`](ios/). Both use the glasses' mic and speakers through iOS.
- [x] Document Back Tap / Action Button / Siri triggers and Bluetooth routing.
- [ ] Native SwiftUI app / TestFlight (needs macOS + Apple Developer account).
- [ ] (Optional) Wake-word mode if battery allows.

---

## 4. Prototype Script

- Current implementation: [`main.py`](main.py) + [`ai_phone/`](ai_phone/).
- Original v0 single file, kept verbatim for history:
  [`docs/prototype_original.py`](docs/prototype_original.py).
- Minimal usage:

```powershell
python main.py --once
python main.py --text "The pharmacy closes at six." --speed 0.40
```

Differences from v0:

| v0 prototype | Current implementation |
| :--- | :--- |
| `pydub.AudioSegment._spawn` (private API) | FFmpeg `atempo` / `asetrate` filters |
| Slowing lowers pitch | `tempo` mode preserves pitch |
| Default Windows devices only | `AI_PHONE_INPUT_DEVICE` / `AI_PHONE_OUTPUT_DEVICE` |
| Fixed `recognizer.listen(source)` | VAD with timeout, phrase limit, pre-roll |
| Single shot, no cleanup | Loop, hotkey, `--once`, temp-dir cleanup |
| No error handling for network | Retries on gTTS/LLM, friendly messages |

---

## 5. Execution Log & Open Forum

| Date | Phase | Status | Notes / Adjustments |
| --- | --- | --- | --- |
| 2026-11-07 | Phase 1 | Done (code) | Python 3.14.2, FFmpeg 9.0.1, Git 2.55 verified. `.env.example`, `requirements.txt`, `--check`, `--list-devices` added. Bluetooth pairing is the remaining manual step. |
| 2026-11-07 | Phase 2 | Ready to calibrate | `tempo`, `pitch`, and native `slow=True` modes implemented; `tools/calibrate_speed.py` renders 0.60x-0.30x. FFmpeg verified: 2.0 s tone becomes 4.43 s at 0.45x and 6.63 s at 0.30x. Needs a listening test on the target headset. |
| 2026-11-07 | Phase 3 | Done (code) | sounddevice VAD capture, Google/Whisper STT, OpenAI-compatible LLM with retry, speech-friendly text cleanup, temp-file cleanup. |
| 2026-11-07 | Phase 4 | Done (iOS) | Desktop media-key hotkey and `--once`; iPhone port delivered as a Shortcuts recipe and a Pythonista script in `ios/`. Native `.ipa` needs macOS. |
| 2026-11-07 | QA | Clean | `ruff check` 0 issues, 12 unit tests pass, `compileall` clean, Shortcuts JSON and Pythonista script syntax validated. |
| 2026-11-07 | Call path | Built | `server/` Twilio + OpenAI + Polly SSML call assistant. 16 tests pass. Needs a Twilio number and a Render deploy by the user. |
| 2026-12-15 | v0.2 Web studio | Built | `web/app.py` Flask JSON API + `web/static/` single-page UI (`python main.py --web`, port 7860): chat with auto-played slowed replies, browser mic upload + transcription, voice preview, live speed/mode/language controls, settings saved to `.env`, device picker, self-check modal. Tests inject fake brain/speaker/transcriber. |
| 2026-12-15 | v0.2 Logic | Done | `ai_phone/memory.py` rolling conversation window (CLI, web, and per-CallSid on the call server); `AI_PHONE_MAX_SECONDS` spoken-time word budget; disk TTS cache with LRU eviction; link/emoji/symbol/abbreviation speech cleanup; fixed `whisper_api` backend for SpeechRecognition 3.17 (`recognize_openai`); browser media → 16 kHz WAV via FFmpeg; shared `diagnostics.py`; safe `.env` writer (`envfile.py`). |
| 2026-12-15 | v0.3 Local AI | Done | `ai_phone/llm.py` is local-first: discovers Ollama models (`/api/tags`), auto-picks a fast chat model (`qwen3.5:4b` preferred), talks to native `/api/chat` with `think: false`, exposes provider/active model/models via `/api/status`. No API keys needed. |
| 2026-12-15 | v0.3 TalkMe | Done | Renamed app/website to **TalkMe** (CLI, web, call server, docs, iOS script). New warm editorial frontend: open unboxed layout, paper/terracotta/sage palette, serif display type, custom sun-and-wave illustration + favicon, inline player, local-model picker and offline notice, model picker replaces API key setup. |
| 2026-12-15 | v0.4 Voice UX | Done | Split the web UI into Chat, Voice, and Setup pages; enlarged reading/control text; made 1x the default and added explicit 0.25x/0.5x/1x/2x/3x/4x speed presets. FFmpeg atempo chains support acceleration up to 4x; browser API, CLI, settings, and TTS cache use the same speed range. |
| YYYY-MM-DD | iPhone | Pending | Record the chosen Speak Text rate, glasses model, and whether dictation uses the glasses mic. |
| YYYY-MM-DD | Phase 2 | Pending | Record chosen speed here, e.g. `0.40x tempo`. |

### Open questions

1. **Comprehension vs. duration.** A 20-word cap at 0.35x is still ~20 s of
   audio. If that feels long, lower `AI_PHONE_MAX_WORDS` to 12-15.
2. **Offline requirement?** gTTS + Google STT both need internet. A fully
   offline build would pair `whisper.cpp` with `pyttsx3`/Piper.
3. **Barge-in.** The mic is closed during playback to avoid self-transcription.
   If interrupting matters, add echo cancellation or half-duplex gating.
4. **Button semantics.** Play/pause may control other apps. On iPhone, Back Tap
   or the Action Button is more reliable than the glasses' touch control.

### Next actions

1. Sanity-check the API key with the `curl` command in `ios/README.md`.
2. Pair the glasses; confirm a Voice Memo records from the glasses mic and plays
   through the glasses speakers.
3. Build the **Slow Assistant** Shortcut following `ios/README.md`.
4. Assign **Back Tap** (or the Action Button) and test one full question.
5. Lower the Speak Text rate from 0.35 to 0.25 if it still feels fast.
6. Optional: run `ios/pythonista_assistant.py` in Pythonista for a tunable rate.
7. Desktop-only follow-up: `python tools/calibrate_speed.py` for the PC setup.

---

## 6. iPhone + Bluetooth Glasses Deployment

The primary target is now **iPhone + Bluetooth eyewear**. The desktop Python
app remains for PC use; iOS uses native speech APIs instead.

| Path | Cost | Where | Status |
| :--- | :--- | :--- | :--- |
| **Call assistant** | ~$1/mo + cents/call | `server/README.md` | **Built, needs Twilio + Render accounts** |
| Shortcuts recipe | Free | `ios/README.md` | Ready, user builds in ~10 min |
| Pythonista script | ~$10 app | `ios/pythonista_assistant.py` | Ready to copy and run |
| Native SwiftUI app | Mac + $99/yr | not included | Needs macOS/Xcode |

### 6a. Hands-free path: phone call (no app, no unlocking)

The user does not hold or look at the phone, so the call path is the primary
hands-free design:

```
caller (iPhone, glasses mic) -> Twilio number -> /voice  (TwiML Gather speech)
      -> /answer -> OpenAI -> TwiML <Say> with <prosody rate="65%"> -> glasses
```

1. Twilio's `<Gather input="speech">` transcribes the question from the call
   audio, so the glasses' call microphone is used automatically.
2. `server/app.py` calls OpenAI and trims the reply to 24 spoken words.
3. `<Say voice="Polly.Joanna"><prosody rate="65%">` plays it back slowly. Basic
   `man`/`woman`/`alice` voices cannot be slowed (no SSML).
4. The reply is nested inside the next `<Gather>`, so the caller can ask again
   without redialling. "Goodbye" hangs up.
5. `TWILIO_AUTH_TOKEN` validates `X-Twilio-Signature` so the public URL cannot
   be used to spend OpenAI credit.

Caveat: the iPhone still carries the call over Bluetooth. If it is left at home,
only Meta AI works.

How the Shortcuts path works:

1. **Dictate Text** (Shortcuts) or `speech.recognize` (Pythonista) captures the
   question through the glasses' HFP microphone.
2. A POST to `api.openai.com/v1/chat/completions` returns two short sentences.
3. **Speak Text** at rate `0.35` (Shortcuts) or `AVSpeechSynthesizer` at `0.38`
   (Pythonista) plays through the glasses' speakers. Apple's rate scale is
   nonlinear, so tune by ear; `0.25` is much slower.

What cannot be done from this Windows machine:

- Build or sign an `.ipa` (needs Xcode on macOS).
- Install anything on the phone remotely. The user must tap through the
  Shortcuts builder or press Run in Pythonista.
- Force the glasses to use their microphone if they are an output-only A2DP
  device. A Voice Memo test reveals this before building the shortcut.

Caveats:

- Glasses switch to call-quality (HFP) audio while the mic is open; that is
  expected and adequate for speech.
- The glasses' touch control usually sends play/pause to iOS, not a custom
  shortcut. Use Back Tap, the Action Button, or Siri to start.
- **Hands-free from a pocket:** rename the shortcut to `Ask`, enable "Hey Siri"
  and "Allow Siri When Locked", then say "Hey Siri, Ask". On iOS 18+ a Vocal
  Shortcut phrase can replace "Hey Siri". The phone must be nearby: the glasses
  cannot run this pipeline without it.
- iOS may require the phone to be unlocked for dictation.
- Keep the OpenAI key restricted and low-budget; Shortcuts stores it in the
  shortcut file.
