from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

MODULE_PATH = Path(__file__).resolve().parents[1] / "render-runner" / "final_video_qc.py"
SPEC = importlib.util.spec_from_file_location("untraced_final_video_qc", MODULE_PATH)
assert SPEC and SPEC.loader
qc = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(qc)


def probe(aspect="9:16"):
    width, height = (720, 1280) if aspect == "9:16" else ((1280, 720) if aspect == "16:9" else (720, 900))
    return {
        "format": {"duration": "12.0"},
        "streams": [
            {"codec_type": "video", "width": width, "height": height, "duration": "12.0", "avg_frame_rate": "24/1", "codec_name": "h264"},
            {"codec_type": "audio", "duration": "12.0", "codec_name": "aac"},
        ],
    }


@pytest.mark.parametrize("aspect", ["9:16", "16:9", "4:5"])
def test_probe_accepts_supported_aspects_and_audio(aspect):
    result = qc.validate_probe_report(probe(aspect), aspect)
    assert result["aspect"] == aspect
    assert result["fps"] == 24
    assert result["audio_codec"] == "aac"


def test_probe_rejects_missing_audio():
    report = probe()
    report["streams"] = report["streams"][:1]
    with pytest.raises(qc.FinalVideoQCError, match="no narration/audio"):
        qc.validate_probe_report(report, "9:16")


def test_probe_rejects_wrong_aspect():
    with pytest.raises(qc.FinalVideoQCError, match="aspect mismatch"):
        qc.validate_probe_report(probe("16:9"), "9:16")


def test_probe_rejects_audio_video_duration_mismatch():
    report = probe()
    report["streams"][1]["duration"] = "3.0"
    with pytest.raises(qc.FinalVideoQCError, match="durations differ"):
        qc.validate_probe_report(report, "9:16")


def test_probe_rejects_unsupported_frame_rate():
    report = probe()
    report["streams"][0]["avg_frame_rate"] = "120/1"
    with pytest.raises(qc.FinalVideoQCError, match="frame rate"):
        qc.validate_probe_report(report, "9:16")


def test_frame_inspector_rejects_empty_bytes():
    with pytest.raises(qc.FinalVideoQCError, match="Could not sample"):
        qc.inspect_frame_bytes(b"", 1.0)
