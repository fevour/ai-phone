# Running AI PHONE on iPhone + Bluetooth glasses

The Python app in the repo root is for Windows/macOS/Linux. iOS cannot run it
directly, so this folder contains the iPhone port.

**Pick one path:**

| Path | Cost | Setup | Best for |
| :--- | :--- | :--- | :--- |
| **0. Call assistant** | ~$1/mo | ~15 min, no code | **Fully hands-free: answer a call on the glasses and talk** |
| **A. Shortcuts** (recommended free) | Free | ~10 minutes, no code | Daily use, Siri / Back Tap / Action Button |
| **B. Pythonista** | Paid app (~$10) | ~5 minutes | More control, visible logs, easily tunable |
| **C. Native app** | Mac + $99/yr | Days | App Store / TestFlight distribution |

> Path 0 lives in [`../server/README.md`](../server/README.md). You call a phone
> number and answer on the glasses — no app to open, no unlocking. Use it when
> the phone stays in your pocket or on a table.

Both A and B use the **glasses microphone and speakers through iOS**, so no
server, no PC, and no FFmpeg are involved. Only the OpenAI request leaves the
phone.

> I cannot install anything on your iPhone remotely. The files and exact steps
> are ready here; the on-device taps are yours.

---

## Before you start

1. Pair the glasses: iPhone **Settings -> Bluetooth -> pair**.
2. Test the audio route:
   - Record a Voice Memo while wearing the glasses. Play it back: it should come
     out of the glasses. If it does, dictation and speech will route there too.
   - If playback still uses the phone speaker, open **Control Center**, tap the
     AirPlay/audio icon, and select the glasses.
3. Create a **restricted** OpenAI key at
   <https://platform.openai.com/api-keys> with a small budget (for example $5).
   Do not reuse your main key: Shortcuts stores it inside the shortcut.
4. Copy the system prompt from [`system_prompt.txt`](system_prompt.txt).

### Sanity-check the API from the PC first

```powershell
$env:OPENAI_API_KEY = "sk-..."
$body = Get-Content ios\openai_request.json -Raw
curl.exe https://api.openai.com/v1/chat/completions `
  -H "Authorization: Bearer $env:OPENAI_API_KEY" `
  -H "Content-Type: application/json" -d $body
```

You should get a JSON response with `choices[0].message.content`. Fix key or
billing here before touching the phone.

---

## Path A - Shortcuts (free, recommended)

This creates a home-screen "app" that dictates, asks OpenAI, and speaks the
answer slowly through the glasses.

### Build the shortcut

1. Open **Shortcuts -> +** and name it **Slow Assistant**.
2. Add **Dictate Text**. Tap its arrow and set:
   - Language: **English (US)** (or your language)
   - Stop Listening: **After Pause**
3. Add **Get Contents of URL**. Tap **Show More** and set:
   - URL: `https://api.openai.com/v1/chat/completions`
   - Method: **POST**
   - Headers:
     - `Authorization` = `Bearer sk-YOUR-KEY`
     - `Content-Type` = `application/json`
   - Request Body: **JSON**
   - Add these fields:

   ```
   model        Text      gpt-4o-mini
   messages     Array
     item 1     Dictionary
         role     Text      system
         content  Text      <paste system_prompt.txt>
     item 2     Dictionary
         role     Text      user
         content  Variable  Dictated Text
   temperature  Number    0.4
   max_tokens   Number    80
   ```

   In the JSON editor, tap **Add new field**, choose the type, then for the
   dictated question tap the value field -> **Select Variable** -> *Dictated
   Text*. Array items are added with **Add Item**; change each item's type to
   **Dictionary**.

   > **If the `messages` array will not nest correctly** (some iOS versions show
   > empty rows), use the fallback: add a **Text** action containing the JSON
   > from [`openai_request.json`](openai_request.json), replace the placeholder
   > with the *Dictated Text* variable, then set Request Body to **File** and
   > pick that Text variable with type `application/json`. Dictated text rarely
   > contains double quotes; if it does, add a **Replace Text** action to turn
   > `"` into `\"` first.

4. Add **Get Dictionary Value**: get `choices` in `Contents of URL`.
5. Add **Get Item from List**: `First Item` from `Dictionary Value`.
6. Add **Get Dictionary Value**: get `message` in `Item from List`.
7. Add **Set Variable**: name `Message`, value = the `Dictionary Value` from
   step 6.
8. Add **Get Dictionary Value**: get `content` in `Message`.
9. Add **Set Variable**: name `Answer`, value = the `Dictionary Value` from
   step 8.
10. Add **Speak Text** with the `Answer` variable. Tap **Show More**:
    - Wait Until Finished: **on**
    - Rate: **0.35** (Apple's default is 0.5; lower is slower)
    - Pitch: **1.0**
    - Voice: pick your preferred voice

    For a truly "ultra-slow" voice, go to **Settings -> Accessibility -> Spoken
    Content -> Voices -> English** and download an **Enhanced** or **Premium**
    voice first; those sound much better when slowed down. Apple's rate scale is
    not linear: `0.35` is clearly slower than default, but it is not literally
    0.35x of normal speed. Tune by ear and go down to `0.25` if needed.

11. Tap **Run** and answer the prompt. You should hear the reply in the glasses.

### Trigger it without opening the app

- **Back Tap** (all iPhones with iOS 14+): Settings -> Accessibility -> Touch ->
  Back Tap -> **Double Tap** -> Slow Assistant.
- **Action Button** (iPhone 15 Pro and later): Settings -> Action Button ->
  Shortcut -> Slow Assistant.
- **Siri**: "Hey Siri, Slow Assistant".
- **Home Screen icon**: in Shortcuts, long-press the shortcut -> **Add to Home
  Screen**.

The glasses' own touch control usually sends play/pause to the phone instead of
launching a shortcut. Use Back Tap, the Action Button, or Siri to start the
assistant; the glasses still handle the mic and speaker.

### Glasses-specific notes

- **Ray-Ban Meta / Oakley Meta:** pair normally. They support calls (HFP, with
  mic) and media (A2DP); Shortcuts audio plays through them. "Hey Meta" calls
  Meta AI, not Siri, so start this shortcut with Back Tap or Siri.
- **Output-only glasses:** if a Voice Memo records from the phone, the glasses
  have no usable mic. Dictation will use the iPhone mic, but the answer can
  still play through the glasses.
- **Test before building:** make a phone call through the glasses. If call audio
  and the other person hearing you both work, the HFP mic path is good.

### Truly hands-free (phone in a pocket, not in your hand)

The glasses' **"Hey Meta"** assistant cannot run iOS Shortcuts. The trigger has
to come from the iPhone, with the phone nearby.

1. In Shortcuts, rename the shortcut to one short word: **Ask**.
2. Settings -> **Siri & Search**:
   - Listen for **"Hey Siri"**: on (choose **Always** if offered)
   - **Allow Siri When Locked**: on
3. Settings -> **Shortcuts** -> **Advanced** -> **Allow Running When Locked**: on.
4. Put the phone in your pocket, wear the glasses, and say:

   **"Hey Siri, Ask."**

   Then speak your question. The dictation and the slow answer should use the
   glasses' mic and speakers.

5. If Siri does not hear you from the pocket, use **Vocal Shortcuts** (iOS 18+):
   Settings -> Accessibility -> **Vocal Shortcuts** -> Set Up -> choose
   **Shortcut** -> **Ask** -> train a phrase such as "Hey assistant". After
   that, say only that phrase; no "Hey Siri" is needed.

6. Test once with the screen locked. If iOS insists on an unlock before
   dictation, that is an iOS restriction. Options: keep the phone unlocked while
   it is in your pocket, or use a native background-listening app (needs macOS).

**If the phone is not with you at all**, this design cannot work: the glasses
need the iPhone for internet and for the API call. Only Meta AI runs standalone
on the glasses, and it cannot run this custom assistant.

### Troubleshooting

| Symptom | Fix |
| :--- | :--- |
| `401` / "Invalid Authentication" | Header must be exactly `Bearer sk-...` (space after Bearer). |
| API error about `messages` | Rebuild the `messages` array: two dictionaries, `role` + `content`. |
| Shortcut says "Could not convert..." | A JSON field has the wrong type; `temperature`/`max_tokens` must be Number. |
| No sound / phone speaker | Control Center -> audio output -> glasses. Re-test with a Voice Memo. |
| Dictation uses the phone mic | The glasses may be output-only. Test a Voice Memo; if it uses the phone mic, no app can change that. |
| Speech is still too fast | Lower Rate to `0.25`; download a Premium voice. |
| Answer is cut off | Raise `max_tokens` to 120 and keep the 20-word system prompt. |
| `400 Unsupported parameter: max_tokens` | Use `gpt-4o-mini`, or rename the field to `max_completion_tokens` for newer models. |
| Empty answer / nothing spoken | Add **Quick Look** after *Get Contents of URL* to inspect the raw JSON, then remove it. |
| Asks for permission every run | First run: **Allow**, then in Settings -> Shortcuts -> Advanced enable **Allow Running Scripts** / always-allow for api.openai.com. |
| Works unlocked, not locked | iOS may require unlock for dictation. Use Back Tap after unlocking. |

### Optional: skip the JSON building

If the **ChatGPT** app is installed and your iOS version offers the **Ask
ChatGPT** action, you can replace steps 3-9 with:

1. **Ask ChatGPT** -> prompt = system prompt + `Dictated Text`.
2. **Speak Text** the result.

It is fewer actions, but you lose control over `max_tokens` and the model.

---

## Path B - Pythonista (closest to the desktop app)

Use this if you want visible logs, a tunable speech rate, or you already own
Pythonista.

1. Install **Pythonista 3** from the App Store.
2. Copy [`pythonista_assistant.py`](pythonista_assistant.py) to the phone:
   email it to yourself, put it in iCloud Drive, or AirDrop it, then open it in
   Pythonista (Share -> Copy -> Pythonista, or Files -> Pythonista).
3. Tap **Run**. The first run asks for your OpenAI key and stores it in the iOS
   keychain.
4. Speak after `Listening...`. The answer is printed and spoken through the
   glasses.
5. Tune `SPEECH_RATE` at the top of the file: `0.38` is a good start, `0.30` is
   very slow, `0.50` is Apple's default.

Limits: Pythonista must stay in the foreground, and iOS speech recognition
stops after roughly one minute per utterance. For all-day use, prefer Shortcuts.

---

## Path C - Native App Store app

A real `.ipa` cannot be built from this Windows machine. It needs:

1. A Mac with **Xcode**.
2. An Apple Developer account for TestFlight/App Store ($99/year), or a free
   account for 7-day sideloads via Xcode.
3. A SwiftUI app using:
   - `SFSpeechRecognizer` + `AVAudioEngine` for mic capture
   - `URLSession` for the OpenAI request
   - `AVSpeechSynthesizer` with `rate = 0.4` for slow speech
   - `AVAudioSession` category `.playAndRecord` with `.allowBluetooth` so the
     glasses are used

The Pythonista script in this folder is a working reference for the exact
request and speech-rate logic.

---

## Security and privacy

- The API key lives in the shortcut or the iOS keychain. Anyone with the
  shortcut file can read an embedded key, so use a restricted key with a low
  budget and rotate it if you share the shortcut.
- Audio is sent to Apple (dictation) and OpenAI (chat). No server owned by this
  project is involved.
- The glasses are a normal Bluetooth headset; audio quality drops to call quality
  while the mic is active. That is expected.

## Files here

| File | Purpose |
| :--- | :--- |
| `system_prompt.txt` | Paste this into the Shortcuts JSON body or Pythonista |
| `openai_request.json` | Reference request body, also usable with `curl` |
| `pythonista_assistant.py` | Full iPhone script for Pythonista 3 |
| `README.md` | This guide |
