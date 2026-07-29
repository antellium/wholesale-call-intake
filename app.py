"""Wholesale call intake — Render web service (replaces the flaky N8N workflow).

CallRail fires post_call_webhook (inbound AND outbound) to /callrail on this app.
Pipeline, all server-side, no laptop, no local binaries:
  1. Download the recording from CallRail (API-token auth)
  2. Transcribe via OpenAI whisper-1 API
  3. Extract seller fields via Anthropic API (claude-haiku)
  4. Append to the Google Doc (service account from env)

Health: GET /health  ->  {"status":"ok"}

Required env vars (set in Render dashboard):
  CALLRAIL_API_KEY      - to download recordings
  OPENAI_API_KEY        - whisper-1 transcription
  ANTHROPIC_API_KEY     - field extraction
  GOOGLE_SA_JSON_B64    - base64 of the Google service-account.json
  WHOLESALE_DOC_ID      - target Google Doc id
Optional:
  TRACKING_NUMBER       - default 7133963788 (Tony JV Leads); only this line is processed
  MIN_DURATION          - default 45 (seconds); shorter calls are logged, not written
"""
import base64
import json
import os
import re
import tempfile
from datetime import datetime, date
from pathlib import Path

import requests
from fastapi import FastAPI, Request, BackgroundTasks
from fastapi.responses import JSONResponse

CALLRAIL_KEY = os.environ["CALLRAIL_API_KEY"]
OPENAI_KEY = os.environ["OPENAI_API_KEY"]
DOC_ID = os.environ["WHOLESALE_DOC_ID"]
TRACKING = re.sub(r"\D", "", os.environ.get("TRACKING_NUMBER", "7133963788"))[-10:]
MIN_DURATION = int(os.environ.get("MIN_DURATION", "45"))  # transcribe at/above this
MIN_LOG = int(os.environ.get("MIN_LOG", "5"))             # log-only below this (no transcript)
EXTRACT_MODEL = os.environ.get("EXTRACT_MODEL", "gpt-4o-mini")

app = FastAPI()


# ── Google Doc (service account from base64 env) ─────────────────────────────
SCOPES = ["https://www.googleapis.com/auth/documents"]
SEP = "_" * 76 + "\n"
SPENCER_HEADER = "After Call Lookup (for Spencer):"
# Full original 6-field template. Must stay complete — never truncate.
SPENCER_BLANK = "County: \nProperty ID: \nTax Value: \nNear: \nARV (Value): \nOffer: \n"


def _docs_service():
    from google.oauth2 import service_account
    from googleapiclient.discovery import build
    info = json.loads(base64.b64decode(os.environ["GOOGLE_SA_JSON_B64"]))
    creds = service_account.Credentials.from_service_account_info(info, scopes=SCOPES)
    return build("docs", "v1", credentials=creds, cache_discovery=False)


def _norm(phone: str) -> str:
    d = re.sub(r"\D", "", phone or "")
    return d[-10:] if len(d) >= 10 else d


def _fmt_time(s: str) -> str:
    try:
        s2 = s[:16].replace("T", " ")
        return datetime.strptime(s2, "%Y-%m-%d %H:%M").strftime("%-m/%-d/%Y %-I:%M %p")
    except Exception:
        return s


def _paragraphs(doc):
    out = []
    for el in doc["body"]["content"]:
        para = el.get("paragraph")
        if not para:
            continue
        text = "".join(e.get("textRun", {}).get("content", "") for e in para.get("elements", []))
        out.append({"text": text, "startIndex": el["startIndex"], "endIndex": el["endIndex"]})
    return out


def _entries(doc):
    entries, cur = [], []
    for p in _paragraphs(doc):
        s = p["text"].strip()
        if s and set(s) <= {"_"}:
            if cur:
                entries.append(cur)
            cur = []
        else:
            cur.append(p)
    if cur:
        entries.append(cur)
    return entries


def _is_blank_entry(paras) -> bool:
    txt = "\n" + "".join(p["text"] for p in paras)
    return ("\nName: \n" in txt and "\nPhone: \n" in txt
            and re.search(r"Notes: Motivated\? *\n", txt) is not None
            and "Missed Call" not in txt)


def _insert_index(doc) -> int:
    """Insert a new entry AFTER the last real entry (before trailing blanks)."""
    last = 1
    for e in _entries(doc):
        if not _is_blank_entry(e):
            last = e[-1]["endIndex"]
    return last


def _clean_name(name: str) -> str:
    if re.match(r"^[A-Z][A-Z .]+ {2,}(?:TX|CA|OK|AR|NM|LA)$", (name or "").strip()):
        return ""
    return name or ""


def _is_missed(fields: dict) -> bool:
    n = (fields.get("notes_motivated") or "").strip()
    return (n == "Missed Call" or "no dialogue" in n or "Call logged" in n
            or re.search(r"CallRail (?:in|out)bound", n) is not None)


def _find_notes_end(doc, phone):
    """Index just before the newline of the matched entry's 'Notes:' line."""
    target = _norm(phone)
    if not target:
        return None
    paras = _paragraphs(doc)
    for i, p in enumerate(paras):
        if p["text"].strip().startswith("Phone:") and target in _norm(p["text"]):
            for j in range(i + 1, min(i + 25, len(paras))):
                s = paras[j]["text"]
                if s.strip().startswith("Notes:"):
                    return paras[j]["endIndex"] - 1
                if s.strip().startswith(("____", SPENCER_HEADER)):
                    break
    return None


def append_call(fields: dict, direction: str = "Inbound"):
    svc = _docs_service()
    doc = svc.documents().get(documentId=DOC_ID).execute()
    phone = fields.get("phone", "")
    name = _clean_name(fields.get("name", ""))
    missed = _is_missed(fields)
    date_str = fields.get("date", "")
    if date_str and ("T" in date_str or len(date_str) > 10):
        date_str = _fmt_time(date_str)

    notes_end = _find_notes_end(doc, phone)
    if notes_end is not None:
        # Existing contact: fold this call into their Notes (no duplicate fields).
        if missed:
            note = f" {direction} call {date_str}, no voicemail left."
        else:
            note = f" {direction} call {date_str}: {fields.get('notes_motivated','')}"
        svc.documents().batchUpdate(documentId=DOC_ID, body={"requests": [
            {"insertText": {"location": {"index": notes_end}, "text": note}},
            {"updateTextStyle": {
                "range": {"startIndex": notes_end, "endIndex": notes_end + len(note)},
                "textStyle": {"bold": False, "fontSize": {"magnitude": 14, "unit": "PT"}},
                "fields": "bold,fontSize"}}]}).execute()
        return

    idx = _insert_index(doc)
    notes_line = "Missed Call" if missed else f"Motivated? {fields.get('notes_motivated','')}"
    block = SEP
    block += f"Date: {date_str} ({direction})\n"
    block += f"Name: {name}\n"
    block += f"Phone: {phone}\n"
    block += f"Property Address: {fields.get('property_address','')}\n"
    block += f"How many SF: {fields.get('how_many_sf','')}\n"
    block += f"City water or well water: {fields.get('city_water_or_well','')}\n"
    block += f"Back taxes or liens: {fields.get('back_taxes_or_liens','')}\n"
    block += f"Why Selling:? {fields.get('why_selling','')}\n"
    block += f"Asking Price ? {fields.get('asking_price','')}\n"
    block += "Offer: \n"
    block += f"Notes: {notes_line}\n"
    spencer_offset = len(block)
    block += SPENCER_HEADER + "\n" + SPENCER_BLANK

    svc.documents().batchUpdate(documentId=DOC_ID, body={"requests": [
        {"insertText": {"location": {"index": idx}, "text": block}}]}).execute()
    bstart = idx + spencer_offset
    svc.documents().batchUpdate(documentId=DOC_ID, body={"requests": [
        # normalize new block to 14pt non-bold, then bold only the header
        {"updateTextStyle": {"range": {"startIndex": idx, "endIndex": idx + len(block) - 1},
                             "textStyle": {"bold": False, "fontSize": {"magnitude": 14, "unit": "PT"}},
                             "fields": "bold,fontSize"}},
        {"updateTextStyle": {"range": {"startIndex": bstart, "endIndex": bstart + len(SPENCER_HEADER)},
                             "textStyle": {"bold": True}, "fields": "bold"}},
        # breathing room around the divider so entries read as separate blocks
        {"updateParagraphStyle": {"range": {"startIndex": idx, "endIndex": idx + len(SEP)},
                                  "paragraphStyle": {"spaceAbove": {"magnitude": 16, "unit": "PT"},
                                                     "spaceBelow": {"magnitude": 16, "unit": "PT"}},
                                  "fields": "spaceAbove,spaceBelow"}}]}).execute()


# ── Recording -> transcript -> fields ────────────────────────────────────────
def download_recording(rec_url: str, dest: Path) -> bool:
    h = {"Authorization": f"Token token={CALLRAIL_KEY}"}
    r = requests.get(rec_url, headers=h, timeout=90, allow_redirects=True)
    r.raise_for_status()
    if "json" in r.headers.get("Content-Type", ""):
        real = r.json().get("url")
        if not real:
            return False
        r = requests.get(real, timeout=90, allow_redirects=True)
        r.raise_for_status()
    dest.write_bytes(r.content)
    return dest.stat().st_size > 1000


def transcribe(audio: Path) -> str:
    from openai import OpenAI
    client = OpenAI(api_key=OPENAI_KEY)
    with audio.open("rb") as f:
        resp = client.audio.transcriptions.create(model="whisper-1", file=f,
                                                   language="en", response_format="text")
    return resp if isinstance(resp, str) else getattr(resp, "text", "")


EXTRACT_PROMPT = """You are extracting data from a wholesale real-estate seller call.
Return ONLY a JSON object with these exact keys (no markdown, no prose):
{{"date":"","name":"","phone":"","property_address":"","how_many_sf":"","city_water_or_well":"","back_taxes_or_liens":"","why_selling":"","asking_price":"","notes_motivated":""}}
Rules:
- Empty string for anything not stated. Never guess numbers.
- name: the seller's actual spoken name, not CallRail's caller-ID label.
- notes_motivated: brief summary; flag YES/NO motivated, competing buyers, probate.
Transcript:
---
{transcript}
---"""


def extract_fields(transcript: str, fallback: dict) -> dict:
    from openai import OpenAI
    client = OpenAI(api_key=OPENAI_KEY)
    try:
        resp = client.chat.completions.create(
            model=EXTRACT_MODEL, temperature=0,
            response_format={"type": "json_object"},
            messages=[{"role": "user", "content": EXTRACT_PROMPT.format(transcript=transcript[:40000])}])
        data = json.loads(resp.choices[0].message.content)
        for k, v in fallback.items():
            if not data.get(k):
                data[k] = v
        return data
    except Exception as e:
        print(f"  extract failed ({e}); metadata only")
        return fallback


def process_call(p: dict):
    track = _norm(p.get("tracking_phone_number", ""))
    if track != TRACKING:
        print(f"  skip: line {track} != {TRACKING}")
        return
    dur = int(p.get("duration") or 0)
    rec = p.get("recording") or p.get("recording_url", "")
    name = p.get("customer_name") or p.get("caller_name", "")
    phone = p.get("customer_phone_number") or p.get("caller_number", "")
    when = p.get("start_time") or p.get("created_at", "")
    direction = "Outbound" if (p.get("direction") == "outbound") else "Inbound"

    # Nothing to log for pure misfires (no recording and barely any duration).
    if not rec and dur < MIN_LOG:
        print(f"  skip: {name} {dur}s no recording (misfire)")
        return

    fallback = {"date": when[:16] if when else str(date.today()), "name": name, "phone": phone,
                "property_address": "", "how_many_sf": "", "city_water_or_well": "",
                "back_taxes_or_liens": "", "why_selling": "", "asking_price": "",
                "notes_motivated": f"CallRail {direction.lower()} {dur}s"}
    fields = fallback
    try:
        if rec and dur >= MIN_DURATION:
            with tempfile.TemporaryDirectory() as tmp:
                audio = Path(tmp) / "call.mp3"
                if download_recording(rec, audio):
                    t = transcribe(audio)
                    if t.strip():
                        fields = extract_fields(t, fallback)
            append_call(fields, direction=direction)
            print(f"  APPENDED: {fields.get('name')} | {fields.get('property_address') or '(no address)'}")
        else:
            # Log-only: short call / voicemail / no-answer -> "Missed Call".
            fields["notes_motivated"] = "Missed Call"
            append_call(fields, direction=direction)
            print(f"  MISSED CALL logged: {name} {dur}s")
    except Exception as e:
        print(f"  ERROR: {e}")


@app.post("/callrail")
async def callrail_webhook(request: Request, background_tasks: BackgroundTasks):
    try:
        payload = await request.json()
    except Exception:
        payload = dict(await request.form())
    background_tasks.add_task(process_call, dict(payload))
    return JSONResponse({"status": "ok"})


@app.get("/health")
def health():
    return {"status": "ok"}
