import unittest
from pathlib import Path
from unittest.mock import patch
from subprocess import CompletedProcess

from PIL import Image

from services.reel_multi_speaker_compositor import (
    MultiSpeakerCompositorError,
    composite_multi_speaker_frame,
    _probe_duration,
    _verify_output_duration,
)


class MultiSpeakerCompositorFrameTests(unittest.TestCase):
    def test_two_distinct_rig_layers_are_composited_on_one_frame(self):
        try:
            import cv2  # noqa: F401
            import numpy  # noqa: F401
        except ImportError:
            self.skipTest("OpenCV/numpy are optional local test dependencies")

        source = Image.new("RGB", (64, 64), (30, 30, 30))
        mask_a = Image.new("L", (64, 64), 0)
        mask_b = Image.new("L", (64, 64), 0)
        for x in range(5, 20):
            for y in range(5, 30):
                mask_a.putpixel((x, y), 255)
        for x in range(40, 55):
            for y in range(5, 30):
                mask_b.putpixel((x, y), 255)

        rig_a = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        rig_b = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        for x in range(5, 20):
            for y in range(5, 30):
                rig_a.putpixel((x, y), (220, 20, 20, 255))
        for x in range(40, 55):
            for y in range(5, 30):
                rig_b.putpixel((x, y), (20, 20, 220, 255))

        result = composite_multi_speaker_frame(
            source, [(mask_a, rig_a), (mask_b, rig_b)]
        )
        self.assertEqual(result.getpixel((10, 10)), (220, 20, 20))
        self.assertEqual(result.getpixel((45, 10)), (20, 20, 220))
        self.assertEqual(result.getpixel((32, 50)), (30, 30, 30))

    @patch("services.reel_multi_speaker_compositor.subprocess.run")
    def test_probe_duration_reads_positive_source_duration(self, run):
        run.return_value = CompletedProcess([], 0, stdout="8.25\\n", stderr="")
        self.assertAlmostEqual(_probe_duration(Path("source.mp4")), 8.25)

    @patch("services.reel_multi_speaker_compositor.subprocess.run")
    def test_probe_duration_rejects_zero_duration(self, run):
        run.return_value = CompletedProcess([], 0, stdout="0\\n", stderr="")
        with self.assertRaisesRegex(MultiSpeakerCompositorError, "invalid duration"):
            _probe_duration(Path("source.mp4"))

    def test_output_duration_verifier_accepts_matching_duration(self):
        _verify_output_duration(8.0, 8.05)

    def test_output_duration_verifier_rejects_truncated_output(self):
        with self.assertRaisesRegex(MultiSpeakerCompositorError, "duration mismatch"):
            _verify_output_duration(8.0, 7.4)

    def test_rejects_empty_speaker_layers(self):
        with self.assertRaisesRegex(MultiSpeakerCompositorError, "At least one"):
            composite_multi_speaker_frame(Image.new("RGB", (8, 8)), [])


if __name__ == "__main__":
    unittest.main()
