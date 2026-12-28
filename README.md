# Wholesale Call Intake

Replaces the N8N workflow that kept dying silently. CallRail pushes every
completed call (inbound + outbound) straight to this app, which transcribes it
and writes it to the Spencer Google Doc. No laptop. Nothing to trigger.

```
CallRail post_call_webhook ─▶ /callrail (this app)
   ├─ download recording (CallRail API token)
   ├─ transcribe  (OpenAI whisper-1)
   ├─ extract     (OpenAI gpt-4o-mini)
   └─ append      (Google Doc)
```

Health check: `GET /health` → `{"status":"ok"}`.

The same FastAPI app runs locally, on Render, and as a Vercel Hobby Python
function. Render stays available; this repo does not change production CallRail
webhooks.

## How `/callrail` works

1. CallRail POSTs a JSON body (form-encoded bodies are accepted as a fallback).
   The handler currently parses the payload; it does not verify CallRail HMAC
   signatures.
2. `process_call` keeps only the configured tracking line (`TRACKING_NUMBER`,
   default `7133963788`).
3. Calls under `MIN_LOG` seconds with no recording are ignored.
4. Calls under `MIN_DURATION` (default 45s) are written to the doc as
   `Missed Call` without transcription.
5. Longer calls with a recording are downloaded into
   `tempfile.TemporaryDirectory()` (`/tmp` on Vercel), transcribed with
   Whisper, extracted with GPT, and appended to the Google Doc.

On **local/Render**, `/callrail` returns HTTP 200 immediately and runs
`process_call` in a FastAPI `BackgroundTasks` worker.

On **Vercel** (`VERCEL=1`, set automatically) or when `PROCESS_INLINE=1`, the
request awaits `process_call` before returning HTTP 200. Serverless functions
can freeze after the response is sent, which would otherwise drop the
background work. Pipeline errors are logged and the webhook still returns 200
so CallRail does not treat the delivery as a hard failure.

## Local run

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
export CALLRAIL_API_KEY=...
export OPENAI_API_KEY=...
export GOOGLE_SA_JSON_B64=...
export WHOLESALE_DOC_ID=...
uvicorn app:app --host 0.0.0.0 --port 8000
```

Then open `http://127.0.0.1:8000/health`.

## Tests

```bash
pip install -r requirements-dev.txt
pytest
```

Tests mock CallRail, OpenAI, and Google Docs. They do not need live secrets.

## Render (existing)

`render.yaml` is unchanged. Keep using the Render service until a Vercel
preview has been checked and CallRail is ready to be repointed.

1. **Render → New → Blueprint**, connect this repo. Render reads `render.yaml`.
2. Set `CALLRAIL_API_KEY`, `OPENAI_API_KEY`, `WHOLESALE_DOC_ID`, and
   `GOOGLE_SA_JSON_B64` in the Render Environment tab.
3. Open `https://<your-app>.onrender.com/health` and confirm `{"status":"ok"}`.

## Vercel Hobby preview (before any CallRail change)

Hobby is $0/month. Fluid Compute gives Python functions up to 300 seconds,
which is enough for download + Whisper + extract + Docs. Do **not** point
CallRail at Vercel until the preview `/health` and a mocked or test webhook
look right.

1. Import `antellium/wholesale-call-intake` in Vercel (Framework Preset:
   FastAPI). Root `app.py` is the detected entrypoint; `api/index.py`
   re-exports the same app.
2. Set the same four secrets as Render, plus optional `TRACKING_NUMBER`,
   `MIN_DURATION`, and `MIN_LOG`. Apply them to Preview and Production.
3. Deploy a **Preview** from this branch (or from the pull request). The first
   production deploy of a brand-new Vercel project is live immediately, so
   keep CallRail on the current endpoint until preview checks pass.
4. Open `https://<preview-host>/health` and confirm `{"status":"ok"}`.
5. Optional smoke POST (does not need a real CallRail event; processing will
   skip or fail closed without matching secrets / a real recording):

   ```bash
   curl -sS -X POST "https://<preview-host>/callrail" \
     -H "Content-Type: application/json" \
     -d '{"tracking_phone_number":"7133963788","duration":3}'
   ```

   Expect `{"status":"ok"}`. Check Vercel function logs for `skip` / `ERROR`.
6. Only after preview looks good, promote or deploy production, then repoint
   CallRail inbound + outbound post-call webhooks.

Python is pinned to 3.12 via `.python-version`. `python-multipart` is included
so form-encoded CallRail bodies parse on Vercel.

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
- Logs: Render dashboard or Vercel Runtime Logs. Every call prints
  `APPENDED …` or `skip …` or `ERROR …`.
