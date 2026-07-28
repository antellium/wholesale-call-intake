# Wholesale Call Intake — Render service

Replaces the N8N workflow that kept dying silently. CallRail pushes every
completed call (inbound + outbound) straight to this app, which transcribes it
and writes it to the Spencer Google Doc. No laptop. Nothing to trigger.

```
CallRail post_call_webhook ─▶ /callrail (this app on Render)
   ├─ download recording (CallRail API token)
   ├─ transcribe  (OpenAI whisper-1)
   ├─ extract     (OpenAI gpt-4o-mini)
   └─ append      (Google Doc)
```

## One-time deploy (about 10 minutes)

1. **Put these 4 files in a GitHub repo** (private is fine):
   `app.py`, `requirements.txt`, `render.yaml`, `README.md`.
   Do NOT commit `GOOGLE_SA_JSON_B64.txt` or any `*.json` — `.gitignore` already blocks them.

2. **Render → New → Blueprint**, connect that repo. Render reads `render.yaml`
   and creates the `wholesale-call-intake` web service on the Starter plan
   (Starter, not Free — Free sleeps and drops webhooks).

3. **Set the 4 secret env vars** in the Render service (Environment tab).
   Values you already have in `~/Developer/.env.secure`:
   - `CALLRAIL_API_KEY`
   - `OPENAI_API_KEY`
   - `WHOLESALE_DOC_ID` = `1G7AC65NNwyf2dEsdhb9petZMC6wWRZ46t2SCR3zcCE0`
   - `GOOGLE_SA_JSON_B64` = paste the full contents of `GOOGLE_SA_JSON_B64.txt`

4. **Deploy.** When it's live, open `https://<your-app>.onrender.com/health`.
   It should return `{"status":"ok"}`.

5. **Send me the live URL.** I repoint CallRail's inbound + outbound webhooks
   from the old N8N endpoint to the new one via the API. Done.

## Notes
- Google Doc must be shared (Editor) with the service account:
  `vineyard-park-homes@notion-airtable-sync-452406.iam.gserviceaccount.com`
  (already shared — it's been writing to this doc).
- Only the `7133963788` line is processed.
- Calls 45s and longer are transcribed and extracted into the doc.
- Shorter calls (voicemails, no-answers) are still written to the doc as a
  logged call ("call came in, no dialogue"), just without a transcript.
  Pure misfires under 5s with no recording are ignored. Tune with
  `MIN_DURATION` (transcribe threshold) and `MIN_LOG` (log threshold) env vars.
- Logs: Render dashboard → the service → Logs. Every call prints
  `APPENDED …` or `skip …` or `ERROR …`, so failures are visible now.
