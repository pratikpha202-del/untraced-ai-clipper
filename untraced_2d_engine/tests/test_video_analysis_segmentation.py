import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
import numpy as np
from PIL import Image
from untraced_2d_engine.video_analysis.segmentation import SegmentationError, segment_person_sequence

class FakeSegmenter:
    def process(self, _rgb):
        mask = np.zeros((24, 32), dtype=np.float32)
        mask[4:20, 8:24] = 0.95
        return SimpleNamespace(segmentation_mask=mask)

class MissingMaskSegmenter:
    def process(self, _rgb):
        return SimpleNamespace(segmentation_mask=None)

class SegmentationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.frames = []
        for i in range(2):
            path = Path(self.temp.name) / f"frame{i}.png"
            Image.new("RGB", (32, 24), "white").save(path)
            self.frames.append(path)
    def tearDown(self):
        self.temp.cleanup()
    def test_writes_grayscale_alpha_masks(self):
        paths = segment_person_sequence(self.frames, Path(self.temp.name) / "masks",
                                        segmenter=FakeSegmenter(), blur_radius=0)
        self.assertEqual(len(paths), 2)
        with Image.open(paths[0]) as matte:
            self.assertEqual(matte.mode, "L")
            self.assertEqual(matte.size, (32, 24))
            self.assertGreater(matte.getpixel((12, 10)), 200)
            self.assertEqual(matte.getpixel((0, 0)), 0)
    def test_fails_when_mask_missing(self):
        with self.assertRaisesRegex(SegmentationError, "no segmentation mask"):
            segment_person_sequence(self.frames, Path(self.temp.name) / "bad",
                                    segmenter=MissingMaskSegmenter())
    def test_rejects_wrong_shape(self):
        class Wrong:
            def process(self, _rgb):
                return SimpleNamespace(segmentation_mask=np.zeros((2, 2)))
        with self.assertRaisesRegex(SegmentationError, "invalid segmentation mask"):
            segment_person_sequence(self.frames, Path(self.temp.name) / "bad2", segmenter=Wrong())

if __name__ == "__main__":
    unittest.main()
