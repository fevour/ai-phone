# START HERE — one page

Goal: you call a number, answer on the iWire, ask a question, hear a slow answer.
Setup time: about 25 minutes. Everything else is already built.

You need three free accounts: **OpenAI**, **Twilio**, **Render**.

---

## 1. OpenAI key — 5 min

1. Open <https://platform.openai.com/api-keys>
2. **Create new secret key** → name it `ai-phone`
3. Set a **monthly budget of $5** on the same page (Limits).
4. Copy the key (`sk-...`). You paste it in step 3.

## 2. Twilio number — 5 min

1. Sign up at <https://www.twilio.com/try-twilio>
2. If it asks what you are building, choose **Voice** and **With code**
   (Programmable Voice). If you already picked something else, nothing breaks —
   just skip Twilio's sample app.
3. **Phone Numbers → Manage → Buy a number**
4. Tick **Voice**, buy any number (~$1.15/month).
5. **Phone Numbers → Verified Caller IDs** → add your own mobile number and
   confirm the code. (Needed by trial accounts.)
6. From the Twilio **Console home page**, copy the **Auth Token**.

> Trial accounts play a short notice before the assistant. That is normal.
> Upgrade later if it bothers you.

## 3. Deploy on Render — 10 min

1. Put this project in a GitHub repository.
2. <https://render.com> → **New** → **Blueprint** → choose the repository.
3. Render finds `render.yaml` (in the repository root). Paste these when asked:

| Variable | Value |
| :--- | :--- |
| `OPENAI_API_KEY` | the `sk-...` key from step 1 |
| `TWILIO_AUTH_TOKEN` | the token from step 2 |

   The server finds its own public URL, so nothing else is needed.
   `AI_PHONE_PUBLIC_URL` exists only for custom domains; leave it unset.

4. Wait for "Live". Open the URL in a browser. You must see:

   ```json
   {"service":"ai-phone-call","status":"ok"}
   ```

   If you see an error, stop here and send me the message.

## 4. Connect the number — 2 min

1. Twilio → **Phone Numbers → Manage → Active numbers → your number**
2. **Voice Configuration → A call comes in**
3. Webhook: `https://YOUR-APP.onrender.com/voice` — Method: **HTTP POST**
4. **Save**.

## 5. Stop it sleeping — 2 min (free plan only)

1. <https://cron-job.org> → free account → **Create cronjob**
2. URL: `https://YOUR-APP.onrender.com/health`
3. Every **10 minutes**.
4. Save.

Without this, the first call after 15 idle minutes can fail.

## 6. First call

1. Save the Twilio number in Contacts as **Assistant**.
2. Call it. Answer **on the iWire**.
3. Hear *"Ask your question now."*
4. Ask: **"What is the weather?"** — then pause.
5. About 2–3 seconds later the answer plays slowly.
6. Ask another question, or say **"goodbye"** to hang up.

---

## Tuning (only if needed)

Render → your service → **Environment** → change → save.

| If this happens | Change |
| :--- | :--- |
| Answer is too fast | `AI_PHONE_RATE` = `60%` |
| Answer is too slow or unclear | `AI_PHONE_RATE` = `70%` |
| It cuts off your question | `AI_PHONE_SPEECH_TIMEOUT` = `4` |
| It hears nothing | `AI_PHONE_INPUT_TIMEOUT` = `15` |
| Wrong language | `AI_PHONE_LANGUAGE` = e.g. `en-GB` |

## Cost

- Twilio number: **~$1.15 / month**
- Each conversation: **a few cents**
- Render: **$0** (free plan)
- OpenAI: **pennies**

## If it fails

Open Render → your service → **Logs**. Send me:
1. The last 20 lines of the log.
2. The exact message you hear on the call.
3. The Twilio error code, if the console shows one (e.g. `11200`).
