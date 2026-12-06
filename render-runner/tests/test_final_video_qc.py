"""Technical integrity checks for final MP4 delivery."""
from __future__ import annotations

import sys
import unittest
from io import BytesIO

from PIL import Image
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from final_video_qc import FinalVideoQCError, inspect_frame_bytes, validate_probe_report


def probe(aspect="9:16"):
    width, height = (720, 1280) if aspect == "9:16" else ((1280, 720) if aspect == "16:9" else (720, 900))
    return {
        "format": {"duration": "12.0"},
        "streams": [
            {"codec_type": "video", "width": width, "height": height, "duration": "12.0", "avg_frame_rate": "24/1", "codec_name": "h264"},
            {"codec_type": "audio", "duration": "12.0", "codec_name": "aac"},
        ],
    }


class FinalVideoQCTests(unittest.TestCase):
    def test_probe_accepts_supported_aspects_and_audio(self):
        for aspect in ("9:16", "16:9", "4:5"):
            with self.subTest(aspect=aspect):
                result = validate_probe_report(probe(aspect), aspect)
                self.assertEqual(result["aspect"], aspect)
                self.assertEqual(result["fps"], 24)
                self.assertEqual(result["audio_codec"], "aac")

    def test_probe_rejects_missing_audio(self):
        report = probe()
        report["streams"] = report["streams"][:1]
        with self.assertRaisesRegex(FinalVideoQCError, "no narration/audio"):
            validate_probe_report(report, "9:16")

    def test_probe_rejects_wrong_aspect(self):
        with self.assertRaisesRegex(FinalVideoQCError, "aspect mismatch"):
            validate_probe_report(probe("16:9"), "9:16")

    def test_probe_rejects_audio_video_duration_mismatch(self):
        report = probe()
        report["streams"][1]["duration"] = "3.0"
        with self.assertRaisesRegex(FinalVideoQCError, "durations differ"):
            validate_probe_report(report, "9:16")

    def test_probe_uses_format_duration_when_stream_duration_is_unavailable(self):
        report = probe()
        report["streams"][0]["duration"] = "N/A"
        report["streams"][1]["duration"] = None
        result = validate_probe_report(report, "9:16")
        self.assertEqual(result["video_duration_seconds"], 12.0)
        self.assertEqual(result["audio_duration_seconds"], 12.0)

    def test_probe_rejects_unsupported_frame_rate(self):
        report = probe()
        report["streams"][0]["avg_frame_rate"] = "120/1"
        with self.assertRaisesRegex(FinalVideoQCError, "frame rate"):
            validate_probe_report(report, "9:16")

    def test_frame_inspector_rejects_empty_bytes(self):
        with self.assertRaisesRegex(FinalVideoQCError, "Could not sample"):
            inspect_frame_bytes(b"", 1.0)

    def test_frame_inspector_accepts_visible_frame(self):
        image = Image.new("RGB", (640, 360), (45, 60, 80))
        buffer = BytesIO()
        image.save(buffer, format="PNG")
        result = inspect_frame_bytes(buffer.getvalue(), 2.5)
        self.assertGreater(result["mean_luma"], 0.5)
        self.assertEqual(result["timestamp_seconds"], 2.5)

    def test_frame_inspector_rejects_all_black_frame(self):
        image = Image.new("RGB", (640, 360), (0, 0, 0))
        buffer = BytesIO()
        image.save(buffer, format="PNG")
        with self.assertRaisesRegex(FinalVideoQCError, "effectively all black"):
            inspect_frame_bytes(buffer.getvalue(), 3.0)


if __name__ == "__main__":
    unittest.main()
