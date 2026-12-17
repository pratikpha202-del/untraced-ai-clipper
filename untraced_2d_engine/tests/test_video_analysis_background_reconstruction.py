import tempfile
import unittest
from pathlib import Path
import numpy as np
from PIL import Image
from untraced_2d_engine.video_analysis.background_reconstruction import (
    BackgroundReconstructionError, reconstruct_background_plate)

class BackgroundPlateTests(unittest.TestCase):
    def test_combines_visible_pixels_and_leaves_unseen_transparent(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            frames, masks = [], []
            for i in range(2):
                frame = np.zeros((2, 3, 3), dtype=np.uint8)
                frame[:] = (10 + i * 10, 20, 30)
                mask = np.zeros((2, 3), dtype=np.uint8)
                mask[:, 1] = 255 if i == 0 else 0
                mask[:, 2] = 255
                fp, mp = root / f"f{i}.png", root / f"m{i}.png"
                Image.fromarray(frame).save(fp)
                Image.fromarray(mask).save(mp)
                frames.append(fp); masks.append(mp)
            result = reconstruct_background_plate(frames, masks, root / "out")
            with Image.open(result["plate_path"]) as plate:
                rgba = np.asarray(plate)
                self.assertEqual(tuple(rgba[0, 0]), (15, 20, 30, 255))
                self.assertEqual(rgba[0, 1, 3], 255)
                self.assertEqual(rgba[0, 2, 3], 0)
            self.assertEqual(result["unobserved_pixel_count"], 2)
    def test_rejects_dimension_mismatch(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            f1, f2, m1, m2 = [root / n for n in ("f1.png","f2.png","m1.png","m2.png")]
            Image.new("RGB", (4,4)).save(f1); Image.new("RGB", (5,4)).save(f2)
            Image.new("L", (4,4)).save(m1); Image.new("L", (5,4)).save(m2)
            with self.assertRaisesRegex(BackgroundReconstructionError, "identical dimensions"):
                reconstruct_background_plate([f1,f2], [m1,m2], root / "out")

if __name__ == "__main__":
    unittest.main()
