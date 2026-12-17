import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from untraced_2d_engine.video_analysis.compositing import (
    CompositingError, composite_replacement_frames,
)


class ReplacementCompositingTests(unittest.TestCase):
    def _inputs(self, root, *, plate_covered=True):
        source = root / "source"
        masks = root / "masks"
        replacement = root / "replacement"
        for folder in (source, masks, replacement):
            folder.mkdir()
        Image.new("RGB", (4, 4), (200, 0, 0)).save(source / "frame_000001.png")
        mask = Image.new("L", (4, 4), 0)
        pixels = mask.load()
        for y in range(1, 3):
            for x in range(1, 3):
                pixels[x, y] = 255
        mask.save(masks / "mask_000001.png")
        overlay = Image.new("RGBA", (4, 4), (0, 0, 0, 0))
        overlay.putpixel((1, 1), (0, 255, 0, 255))
        overlay.save(replacement / "rig_000001.png")
        plate = Image.new("RGBA", (4, 4), (0, 0, 255, 255) if plate_covered else (0, 0, 255, 0))
        if plate_covered:
            # Only the source-person footprint needs clean plate pixels.
            alpha = plate.getchannel("A")
            values = np.asarray(alpha).copy()
            values[:, :] = 0
            values[1:3, 1:3] = 255
            plate.putalpha(Image.fromarray(values.astype("uint8")))
        plate.save(root / "plate.png")
        return source, masks, replacement, root / "plate.png"

    def test_composites_character_over_reconstructed_background(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, masks, replacement, plate = self._inputs(root)
            result = composite_replacement_frames(source, masks, plate, replacement, root / "out")
            self.assertEqual(result["frame_count"], 1)
            self.assertTrue(result["source_actor_removed_within_supplied_masks"])
            self.assertFalse(result["mask_quality_verified"])
            with Image.open(result["frames"][0]) as output:
                self.assertEqual(output.convert("RGB").getpixel((2, 2)), (0, 0, 255))
                self.assertEqual(output.convert("RGB").getpixel((1, 1)), (0, 255, 0))
                self.assertEqual(output.convert("RGB").getpixel((0, 0)), (200, 0, 0))

    def test_fails_when_clean_plate_has_uncovered_person_pixels(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, masks, replacement, plate = self._inputs(root, plate_covered=False)
            with self.assertRaisesRegex(CompositingError, "uncovered foreground pixels"):
                composite_replacement_frames(source, masks, plate, replacement, root / "out")

    def test_fails_on_frame_count_mismatch(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, masks, replacement, plate = self._inputs(root)
            Image.new("L", (4, 4), 0).save(masks / "mask_000002.png")
            with self.assertRaisesRegex(CompositingError, "frame count mismatch"):
                composite_replacement_frames(source, masks, plate, replacement, root / "out")


if __name__ == "__main__":
    unittest.main()
