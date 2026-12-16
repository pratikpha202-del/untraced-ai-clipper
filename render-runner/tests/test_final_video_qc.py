"""Technical integrity checks for final MP4 delivery."""
from __future__ import annotations

import sys
import unittest
from io import BytesIO

from PIL import Image
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from final_video_qc import (FinalVideoQCError, compare_temporal_frames, inspect_frame_bytes, summarize_temporal_motion, validate_probe_report)


def probe(aspect="9:16"):
    width, height = (1080, 1920) if aspect == "9:16" else ((1920, 1080) if aspect == "16:9" else (1080, 1350))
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

    def test_probe_rejects_below_delivery_resolution(self):
        report = probe("16:9")
        report["streams"][0]["width"] = 1280
        report["streams"][0]["height"] = 720
        with self.assertRaisesRegex(FinalVideoQCError, "below the 16:9 delivery target"):
            validate_probe_report(report, "16:9")

    def test_probe_rejects_multiple_audio_streams(self):
        report = probe()
        report["streams"].append({"codec_type": "audio", "duration": "12.0", "codec_name": "aac"})
        with self.assertRaisesRegex(FinalVideoQCError, "exactly one mastered audio stream"):
            validate_probe_report(report, "9:16")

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


    def _png(self, color):
        image = Image.new("RGB", (640, 360), color)
        buffer = BytesIO()
        image.save(buffer, format="PNG")
        return buffer.getvalue()

    def test_frame_inspector_rejects_solid_right_black_pillar(self):
        image = Image.new("RGB", (640, 360), (55, 75, 95))
        from PIL import ImageDraw
        draw = ImageDraw.Draw(image)
        for y in range(0, 360, 10):
            draw.line((0, y, 619, y), fill=(y % 255, 80, 100), width=10)
        draw.rectangle((620, 0, 639, 359), fill=(0, 0, 0))
        buffer = BytesIO()
        image.save(buffer, format="PNG")
        with self.assertRaisesRegex(FinalVideoQCError, "solid black edge bar"):
            inspect_frame_bytes(buffer.getvalue(), 1.0)

    def test_probe_rejects_small_but_material_audio_video_cutoff(self):
        report = probe()
        report["streams"][0]["duration"] = "11.0"
        report["streams"][1]["duration"] = "12.0"
        with self.assertRaisesRegex(FinalVideoQCError, "possible clipped narration"):
            validate_probe_report(report, "9:16")

    def test_temporal_comparison_detects_identical_frames(self):
        frame = self._png((40, 60, 80))
        result = compare_temporal_frames(frame, frame, 2.0)
        self.assertTrue(result["near_duplicate"])
        self.assertEqual(result["mean_pixel_delta"], 0.0)

    def test_temporal_comparison_detects_visible_change(self):
        first = self._png((20, 30, 40))
        second = self._png((220, 210, 200))
        result = compare_temporal_frames(first, second, 4.0)
        self.assertFalse(result["near_duplicate"])
        self.assertGreater(result["changed_pixel_ratio"], 0.9)

    def test_temporal_summary_flags_freeze_like_timeline_for_review(self):
        report = summarize_temporal_motion([
            {"near_duplicate": True}, {"near_duplicate": True},
            {"near_duplicate": True}, {"near_duplicate": True},
        ])
        self.assertEqual(report["status"], "possible_freeze_or_static_hold")
        self.assertTrue(report["visual_review_required"])
        self.assertEqual(report["motion_detected_pairs"], 0)

    def test_temporal_summary_does_not_claim_semantic_visual_qc(self):
        report = summarize_temporal_motion([
            {"near_duplicate": True}, {"near_duplicate": False},
            {"near_duplicate": False}, {"near_duplicate": True},
        ])
        self.assertEqual(report["status"], "motion_detected")
        self.assertIn("cannot assess identity", report["note"])

    def test_temporal_summary_requires_multiple_frame_pairs(self):
        with self.assertRaisesRegex(FinalVideoQCError, "at least three"):
            summarize_temporal_motion([{"near_duplicate": False}])


if __name__ == "__main__":
    unittest.main()
