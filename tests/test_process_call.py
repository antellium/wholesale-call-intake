from pathlib import Path
from unittest.mock import patch

import app as intake


TRACKED = {
    "tracking_phone_number": "+1 (713) 396-3788",
    "duration": 90,
    "recording": "https://example.test/recording.mp3",
    "customer_name": "Pat Seller",
    "customer_phone_number": "7135550100",
    "start_time": "2026-12-28T16:00:00",
    "direction": "inbound",
}


def test_skips_other_tracking_lines():
    payload = dict(TRACKED, tracking_phone_number="7135559999")
    with patch.object(intake, "append_call") as append, patch.object(
        intake, "download_recording"
    ) as download:
        intake.process_call(payload)
    append.assert_not_called()
    download.assert_not_called()


def test_skips_short_misfire_without_recording():
    payload = dict(TRACKED, duration=3, recording="")
    with patch.object(intake, "append_call") as append:
        intake.process_call(payload)
    append.assert_not_called()


def test_short_call_logs_missed_without_transcription():
    payload = dict(TRACKED, duration=20)
    with patch.object(intake, "append_call") as append, patch.object(
        intake, "download_recording"
    ) as download, patch.object(intake, "transcribe") as transcribe:
        intake.process_call(payload)
    download.assert_not_called()
    transcribe.assert_not_called()
    append.assert_called_once()
    fields, kwargs = append.call_args.args[0], append.call_args.kwargs
    assert fields["notes_motivated"] == "Missed Call"
    assert kwargs["direction"] == "Inbound"


def test_long_call_downloads_transcribes_extracts_and_appends(tmp_path):
    def fake_download(url, dest: Path) -> bool:
        dest.write_bytes(b"x" * 2000)
        return True

    extracted = {
        "date": "2026-12-28T16:00",
        "name": "Pat Seller",
        "phone": "7135550100",
        "property_address": "123 Main",
        "how_many_sf": "",
        "city_water_or_well": "",
        "back_taxes_or_liens": "",
        "why_selling": "",
        "asking_price": "",
        "notes_motivated": "YES motivated",
    }

    with patch.object(intake, "download_recording", side_effect=fake_download) as download, patch.object(
        intake, "transcribe", return_value="I want to sell the house"
    ) as transcribe, patch.object(
        intake, "extract_fields", return_value=extracted
    ) as extract, patch.object(intake, "append_call") as append:
        intake.process_call(TRACKED)

    download.assert_called_once()
    transcribe.assert_called_once()
    extract.assert_called_once()
    append.assert_called_once_with(extracted, direction="Inbound")


def test_process_call_swallows_pipeline_errors():
    with patch.object(intake, "download_recording", side_effect=RuntimeError("network")), patch.object(
        intake, "append_call"
    ) as append:
        intake.process_call(TRACKED)
    append.assert_not_called()
