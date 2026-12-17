import unittest

from PIL import Image

from services.reel_multi_speaker_compositor import (
    MultiSpeakerCompositorError,
    composite_multi_speaker_frame,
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

    def test_rejects_empty_speaker_layers(self):
        with self.assertRaisesRegex(MultiSpeakerCompositorError, "At least one"):
            composite_multi_speaker_frame(Image.new("RGB", (8, 8)), [])


if __name__ == "__main__":
    unittest.main()
