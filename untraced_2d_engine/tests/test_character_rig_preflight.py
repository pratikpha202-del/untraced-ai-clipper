import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from untraced_2d_engine.character_asset_pipeline import REQUIRED_CHARACTER_ASSET_PARTS
from untraced_2d_engine.character_rig_preflight import (
    CharacterRigPreflightError,
    run_character_rig_structural_preflight,
)


class CharacterRigPreflightTests(unittest.TestCase):
    @staticmethod
    def create_pack(root: Path):
        reference = root / "reference.png"
        Image.new("RGB", (128, 128), (245, 245, 245)).save(reference)
        for index, part in enumerate(REQUIRED_CHARACTER_ASSET_PARTS):
            image = Image.new("RGBA", (128, 128), (0, 0, 0, 0))
            color = (80 + index * 7, 90 + index * 5, 70 + index * 3, 255)
            ImageDraw.Draw(image).ellipse((40, 30, 88, 98), fill=color)
            image.save(root / f"{part}.png")
        return reference

    def test_valid_pack_passes_only_structural_gate(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            reference = self.create_pack(root)
            report = run_character_rig_structural_preflight("CHAR_01", reference, root)
            self.assertEqual(report["status"], "passed")
            self.assertEqual(report["parts_expected"], 16)
            self.assertEqual(report["parts_validated"], 16)
            self.assertFalse(report["visual_identity_verified"])
            self.assertFalse(report["animation_approved"])
            self.assertEqual(report["remote_calls"], 0)

    def test_missing_part_fails_closed(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            reference = self.create_pack(root)
            (root / "left_hand.png").unlink()
            with self.assertRaises(CharacterRigPreflightError) as caught:
                run_character_rig_structural_preflight("CHAR_01", reference, root)
            self.assertIn("missing_part:left_hand", caught.exception.report["defects"])

    def test_opaque_part_fails_transparency_gate(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            reference = self.create_pack(root)
            Image.new("RGB", (128, 128), (180, 90, 70)).save(root / "head.png")
            with self.assertRaises(CharacterRigPreflightError) as caught:
                run_character_rig_structural_preflight("CHAR_01", reference, root)
            self.assertIn("invalid_transparency:head", caught.exception.report["defects"])

    def test_duplicate_parts_are_warning_not_automatic_failure(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            reference = self.create_pack(root)
            Image.open(root / "left_hand.png").save(root / "right_hand.png")
            report = run_character_rig_structural_preflight("CHAR_01", reference, root)
            self.assertTrue(any("left_hand,right_hand" in item for item in report["warnings"]))


if __name__ == "__main__":
    unittest.main()
