# TalkMe — the call assistant

> **New? Open [`START-HERE.md`](START-HERE.md) first.** It is a one-page
> checklist of the six steps. This file has the details, costs, and tuning.

**You call a phone number, answer on your glasses, and just talk.** No app to
open, no phone to unlock.

```
You: "What is the weather?"
        │  (normal phone call, glasses mic)
        ▼
   Twilio  ──speech──►  this server  ──►  OpenAI
        │                                    │
        ▼                                    ▼
   glasses speaker  ◄── slow voice  ◄── short answer
```

Everything runs in the cloud. The iPhone only needs to be **nearby** (it carries
the call over Bluetooth to the glasses). No Mac, no Xcode, no App Store.

| Cost | Amount (approx.) |
| :--- | :--- |
| Twilio number | ~$1.15 / month |
| Inbound call + speech recognition | a few cents per minute |
| Text-to-speech (Polly) | under a cent per answer |
| OpenAI `gpt-4o-mini` | under a cent per answer |
| Render hosting | free tier, or $7/mo for no sleeping |

A 5-minute conversation typically costs **less than $0.05**.

---

## 1. Deploy the server (10 minutes)

### Option A — Render Blueprint (easiest)

1. Push this folder to a GitHub repository.
2. Go to <https://render.com> → **New** → **Blueprint**.
3. Pick the repository. Render reads `render.yaml` from the repository root and
   creates the service.
4. When it asks for the two secret values, paste:
   - `OPENAI_API_KEY` — your restricted key (`sk-...`)
   - `TWILIO_AUTH_TOKEN` — from the Twilio Console home page

   That is all. The app derives its own public URL from the request, so
   `AI_PHONE_PUBLIC_URL` is only needed if you attach a custom domain.
5. Wait for the deploy, then open the URL. You should see
   `{"service":"talkme-call","status":"ok", ...}`.

### Option B — any Linux host (Fly, Railway, a VPS)

```bash
cd server
pip install -r requirements.txt
gunicorn app:app --bind 0.0.0.0:8000 --workers 1 --threads 4 --timeout 60
```

Set the same environment variables from [`.env.example`](.env.example). The app
needs HTTPS in front of it, because Twilio calls it over the public internet.

### Local test first (no Twilio needed)

```bash
cd server
python app.py --selftest
```

It prints a valid TwiML response. For a real call from your PC, start
`python app.py`, expose it with `ngrok http 5000`, and set
`AI_PHONE_ALLOW_UNSIGNED=1` in `.env`.

---

## 2. Get a Twilio number (5 minutes)

1. Create an account at <https://www.twilio.com/try-twilio>.
2. In the Console: **Phone Numbers → Manage → Buy a number**.
3. Tick **Voice** in the capabilities filter, pick any number, buy it.
4. Open **Phone Numbers → Manage → Active numbers → your number**.
5. Under **Voice Configuration → A call comes in**:
   - Webhook: `https://YOUR-APP.onrender.com/voice`
   - Method: **HTTP POST**
6. Save.

**Trial accounts:** a robot voice plays a trial notice before your assistant, and
only phone numbers you verified can call in. Verify your own number under
**Phone Numbers → Verified Caller IDs**. Upgrade the account (about $20 credit)
to remove the notice.

---

## 3. Use it with the glasses

1. Pair the glasses to the iPhone as usual.
2. Call your Twilio number. Save it in Contacts as **Assistant**.
3. Answer the call **on the glasses** (tap the stem — same as any call).
4. Wait for *"Ask your question now."*
5. Speak normally, then pause. About 3 seconds later the answer plays slowly
   through the glasses.
6. Ask another question without redialling, or say **"goodbye"** to hang up.

Because it is a real phone call, the glasses switch to call audio. That is
exactly what you want: their microphone and speaker are both active.

> The iPhone must be with you — it carries the call over Bluetooth. The glasses
> alone cannot reach the internet.

---

## 4. Tune the voice

Change these in the Render dashboard → **Environment**, then redeploy.

| Variable | Default | What it does |
| :--- | :--- | :--- |
| `AI_PHONE_RATE` | `65%` | Speech speed. `100%` normal, `80%` slow, `60%` very slow. |
| `AI_PHONE_VOICE` | `Polly.Joanna` | Try `Polly.Matthew`, `Polly.Amy`, `Polly.Brian`. |
| `AI_PHONE_LANGUAGE` | `en-US` | Match the language you speak. |
| `AI_PHONE_MAX_WORDS` | `24` | Hard cap on answer length. |
| `AI_PHONE_SPEECH_TIMEOUT` | `3` | Silence (seconds) before your question is sent. Raise to `4` if it cuts you off. |
| `AI_PHONE_INPUT_TIMEOUT` | `10` | How long it waits for you to start talking. |
| `AI_PHONE_GREETING` | `Ask your question now.` | The first sentence you hear. |
| `AI_PHONE_HISTORY_TURNS` | `3` | Previous question/answer pairs remembered per call (follow-ups work). Set `0` for stateless calls. |
| `AI_PHONE_SPEECH_MODEL` | empty | Set to `phone_call` for better recognition on phone audio. Test before keeping it. |

Keep `Polly.Joanna`-style names (standard voices). The cheap `man` / `woman` /
`alice` voices **cannot be slowed down** because they do not support SSML.

If `phone_call` produces a Twilio error, clear the variable — the default path
is the most compatible.

---

## 5. Keep it awake on the free tier

Render free services sleep after ~15 minutes idle. A call arriving at a sleeping
service can fail before it wakes.

Pick one:

- **Keep-alive ping:** create a free monitor at <https://cron-job.org> that
  requests `https://YOUR-APP.onrender.com/health` every 10 minutes.
- **Paid plan:** Render Starter ($7/mo) never sleeps.
- **Fly.io:** set `auto_stop_machines = "suspend"` for a ~1 second resume.

---

## 6. Troubleshooting

| Symptom | Fix |
| :--- | :--- |
| Call connects, then silence | Check the Render log. Usually a missing `OPENAI_API_KEY`. |
| "Sorry, I could not reach the assistant" | OpenAI key invalid, out of credit, or a network timeout. Check Render logs. |
| Twilio error 11200 / 11205 | Your server did not answer in time. The free instance is asleep — add the keep-alive ping. |
| Voice is normal speed, not slow | The voice is a basic one. Use a `Polly.*` voice. |
| Voice is distorted | `AI_PHONE_RATE` is too low. Stay at `60%` or above. |
| It cuts off your question | Raise `AI_PHONE_SPEECH_TIMEOUT` to `4` or `5`. |
| It hears nothing at all | Answer the call on the glasses, not the phone. Test a normal call first. |
| Every call is rejected with HTTP 403 | `TWILIO_AUTH_TOKEN` or `AI_PHONE_PUBLIC_URL` is wrong. The URL must match exactly, including `https`. |
| Trial message before the assistant | Upgrade the Twilio account. |

Logs: Render dashboard → your service → **Logs**. Every turn is logged as
`turn=1 speech='...'`.

---

## 7. Security

- `TWILIO_AUTH_TOKEN` makes the server verify Twilio's request signature, so
  strangers cannot call your URL directly and burn your OpenAI credit.
- Use a **restricted OpenAI key** with a low monthly budget.
- OpenAI receives the transcript of your questions. Twilio receives the audio.
  Nothing is stored by this server; logs only keep the recognised text.
- Keep `AI_PHONE_ALLOW_UNSIGNED=0` in production.

---

## Files

| File | Purpose |
| :--- | :--- |
| `app.py` | Flask app, TwiML, OpenAI call, speech cleanup |
| `tests/test_app.py` | 16 tests: TwiML shape, escaping, silence, goodbye, signature checks |
| `requirements.txt` | Flask, requests, dotenv, Twilio, gunicorn |
| `../render.yaml` | One-click Render blueprint (must stay at the repo root) |
| `.env.example` | Every setting with comments |
