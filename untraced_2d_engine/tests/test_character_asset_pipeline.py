import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from untraced_2d_engine.character_asset_pipeline import (
    REQUIRED_CHARACTER_ASSET_PARTS,
    CharacterAssetPipelineError,
    build_character_asset_brief,
    validate_character_asset_pack,
)


class CharacterAssetPipelineTests(unittest.TestCase):
    def profile(self):
        return {
            "character_id": "hero",
            "identity_lock": True,
            "description": "young adult anime hero with a stable face and proportions",
            "face": "soft angular face, dark eyes",
            "hair": "messy black hair",
            "skin_description": "warm medium-brown skin",
            "outfit": {"top": "forest-green overshirt", "trousers": "charcoal"},
            "identity_anchors": {"eyes": "dark brown", "hair": "messy black"},
            "negative_constraints": ["no outfit changes", "no face redesign"],
        }

    def test_brief_contains_all_parts_and_zero_paid_policy(self):
        brief = build_character_asset_brief(
            self.profile(), reference_image="approved/hero_reference.png"
        )
        self.assertEqual(set(brief["required_parts"]), set(REQUIRED_CHARACTER_ASSET_PARTS))
        self.assertEqual(len(brief["assets"]), len(REQUIRED_CHARACTER_ASSET_PARTS))
        self.assertTrue(all(item["transparent_rgba"] for item in brief["assets"]))
        self.assertFalse(brief["generation_policy"]["paid_services_allowed"])
        self.assertFalse(brief["generation_policy"]["automatic_paid_fallback"])
        self.assertIn("hero", brief["assets"][0]["prompt"])

    def test_brief_requires_identity_lock_and_reference(self):
        profile = self.profile()
        profile["identity_lock"] = False
        with self.assertRaises(CharacterAssetPipelineError):
            build_character_asset_brief(profile, reference_image="ref.png")
        profile["identity_lock"] = True
        with self.assertRaises(CharacterAssetPipelineError):
            build_character_asset_brief(profile, reference_image="")

    def test_pack_qc_accepts_complete_transparent_png_parts(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            Image.new("RGB", (64, 64), "white").save(root / "reference.png")
            assets = []
            for part in REQUIRED_CHARACTER_ASSET_PARTS:
                image = Image.new("RGBA", (32, 32), (0, 0, 0, 0))
                for x in range(8, 24):
                    for y in range(8, 24):
                        image.putpixel((x, y), (20, 80, 120, 255))
                filename = f"{part}.png"
                image.save(root / filename)
                assets.append({"id": part, "filename": filename})
            manifest = {
                "character_id": "hero",
                "identity_lock": True,
                "reference_image": "reference.png",
                "assets": assets,
            }
            path = root / "character_asset_manifest.json"
            path.write_text(json.dumps(manifest), encoding="utf-8")
            result = validate_character_asset_pack(path)
            self.assertTrue(result["complete"])
            self.assertEqual(result["assets_checked"], len(REQUIRED_CHARACTER_ASSET_PARTS))
            self.assertEqual(result["identity_visual_review"], "required_not_automated")

    def test_pack_qc_rejects_missing_part(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            Image.new("RGB", (8, 8), "white").save(root / "reference.png")
            path = root / "manifest.json"
            path.write_text(json.dumps({
                "character_id": "hero",
                "identity_lock": True,
                "reference_image": "reference.png",
                "assets": [],
            }), encoding="utf-8")
            with self.assertRaisesRegex(CharacterAssetPipelineError, "incomplete"):
                validate_character_asset_pack(path)

    def test_pack_qc_rejects_opaque_part_background(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            Image.new("RGB", (8, 8), "white").save(root / "reference.png")
            assets = []
            for part in REQUIRED_CHARACTER_ASSET_PARTS:
                Image.new("RGBA", (16, 16), (20, 80, 120, 255)).save(root / f"{part}.png")
                assets.append({"id": part, "filename": f"{part}.png"})
            path = root / "manifest.json"
            path.write_text(json.dumps({
                "character_id": "hero",
                "identity_lock": True,
                "reference_image": "reference.png",
                "assets": assets,
            }), encoding="utf-8")
            with self.assertRaisesRegex(CharacterAssetPipelineError, "transparent"):
                validate_character_asset_pack(path)

    def test_pack_qc_blocks_path_traversal(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            Image.new("RGB", (8, 8), "white").save(root / "reference.png")
            assets = [{"id": part, "filename": f"{part}.png"} for part in REQUIRED_CHARACTER_ASSET_PARTS]
            assets[0]["filename"] = "../outside.png"
            path = root / "manifest.json"
            path.write_text(json.dumps({
                "character_id": "hero",
                "identity_lock": True,
                "reference_image": "reference.png",
                "assets": assets,
            }), encoding="utf-8")
            with self.assertRaisesRegex(CharacterAssetPipelineError, "escapes"):
                validate_character_asset_pack(path)


if __name__ == "__main__":
    unittest.main()
