import json
import tempfile
import unittest
from pathlib import Path
from PIL import Image, ImageDraw
from untraced_2d_engine.rig_authoring import RigAuthoringError, build_character_rig

class RigAuthoringTests(unittest.TestCase):
    def test_builds_locked_rig_and_named_eye_states(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            atlas = Image.new("RGBA", (100, 120), (0, 0, 0, 0))
            draw = ImageDraw.Draw(atlas)
            draw.rectangle((10, 10, 39, 59), fill=(220, 100, 80, 255))
            draw.rectangle((50, 10, 79, 19), fill=(20, 30, 40, 255))
            draw.rectangle((50, 30, 79, 39), fill=(20, 30, 40, 255))
            atlas.save(root / "atlas.png")
            spec = {"character_id":"hero_v1","origin":[50,60],"parts":[
                {"id":"torso","rect":[10,10,30,50],"pivot":[15,4]},
                {"id":"eyes","rect":[50,10,30,10],"states":{
                    "open":[50,10,30,10],"closed":[50,30,30,10]}}
            ]}
            (root / "spec.json").write_text(json.dumps(spec))
            result = build_character_rig(root/"atlas.png", root/"spec.json", root/"out")
            char = result["character"]
            self.assertTrue(char["identity_lock"])
            self.assertEqual([p["id"] for p in char["rig"]], ["torso","eyes"])
            self.assertEqual(char["rig"][0]["pivot"], [15.0,4.0])
            self.assertIn("closed", char["rig"][1]["states"])
            self.assertTrue((root/"out"/"eyes_closed.png").is_file())
            self.assertEqual(json.loads((root/"out"/"character.json").read_text())["character_id"],"hero_v1")

    def test_rejects_flattened_opaque_character_image(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            Image.new("RGB", (40, 40), (240, 240, 240)).save(root / "flat.png")
            (root / "spec.json").write_text(json.dumps({
                "character_id": "hero",
                "parts": [{"id": "head", "rect": [5, 5, 20, 20]}],
            }))
            with self.assertRaisesRegex(RigAuthoringError, "no transparent pixels"):
                build_character_rig(root / "flat.png", root / "spec.json", root / "out")

    def test_rejects_duplicate_ids(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); Image.new("RGBA",(20,20)).save(root/"a.png")
            (root/"s.json").write_text(json.dumps({"character_id":"hero","parts":[
                {"id":"head","rect":[0,0,5,5]},{"id":"head","rect":[5,0,5,5]}]}))
            with self.assertRaisesRegex(RigAuthoringError,"unique"):
                build_character_rig(root/"a.png",root/"s.json",root/"out")

    def test_rejects_out_of_bounds_rectangles(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); Image.new("RGBA",(20,20)).save(root/"a.png")
            (root/"s.json").write_text(json.dumps({"character_id":"hero","parts":[
                {"id":"head","rect":[18,18,5,5]}]}))
            with self.assertRaisesRegex(RigAuthoringError,"outside"):
                build_character_rig(root/"a.png",root/"s.json",root/"out")

    def test_complete_manifest_checks_all_required_parts_and_png_assets(self):
        from untraced_2d_engine.rig_authoring import validate_character_rig_manifest
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            parts = []
            for part_id in sorted({
                "head", "torso",
                "left_upper_arm", "left_lower_arm", "left_hand",
                "right_upper_arm", "right_lower_arm", "right_hand",
                "left_upper_leg", "left_lower_leg", "left_foot",
                "right_upper_leg", "right_lower_leg", "right_foot",
                "eyes", "mouth",
            }):
                Image.new("RGBA", (8, 8), (220, 120, 90, 255)).save(root / f"{part_id}.png")
                parts.append({"id": part_id, "asset": f"{part_id}.png"})
            manifest = root / "character.json"
            manifest.write_text(json.dumps({
                "character_id": "hero_v1", "identity_lock": True, "rig": parts
            }))
            result = validate_character_rig_manifest(manifest)
            self.assertTrue(result["complete"])
            self.assertEqual(result["parts"], 16)
            self.assertEqual(result["assets_checked"], 16)

    def test_complete_manifest_rejects_missing_required_parts(self):
        from untraced_2d_engine.rig_authoring import validate_character_rig_manifest
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            Image.new("RGBA", (8, 8), (220, 120, 90, 255)).save(root / "head.png")
            manifest = root / "character.json"
            manifest.write_text(json.dumps({
                "character_id": "hero", "identity_lock": True,
                "rig": [{"id": "head", "asset": "head.png"}]
            }))
            with self.assertRaisesRegex(RigAuthoringError, "missing required parts"):
                validate_character_rig_manifest(manifest)

    def test_complete_manifest_rejects_path_escape(self):
        from untraced_2d_engine.rig_authoring import (
            DEFAULT_REQUIRED_RIG_PARTS,
            validate_character_rig_manifest,
        )
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            assets = root / "assets"
            assets.mkdir()
            outside = root / "outside.png"
            Image.new("RGBA", (8, 8), (220, 120, 90, 255)).save(outside)
            parts = []
            for part_id in sorted(DEFAULT_REQUIRED_RIG_PARTS):
                if part_id == "head":
                    asset = "../outside.png"
                else:
                    asset = f"{part_id}.png"
                    Image.new("RGBA", (8, 8), (220, 120, 90, 255)).save(assets / asset)
                parts.append({"id": part_id, "asset": asset})
            rig = assets / "character.json"
            rig.write_text(json.dumps({
                "character_id": "hero", "identity_lock": True, "rig": parts
            }))
            with self.assertRaisesRegex(RigAuthoringError, "escapes"):
                validate_character_rig_manifest(rig)


    def test_preserves_parent_links_and_rejects_cycles(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            atlas = Image.new("RGBA", (40, 40), (0, 0, 0, 0))
            draw = ImageDraw.Draw(atlas)
            draw.rectangle((2, 2, 15, 15), fill=(220, 100, 80, 255))
            draw.rectangle((20, 2, 35, 15), fill=(20, 30, 40, 255))
            atlas.save(root / "atlas.png")
            valid = {"character_id": "hero", "parts": [
                {"id": "torso", "rect": [2, 2, 14, 14]},
                {"id": "head", "rect": [20, 2, 14, 14], "parent": "torso"},
            ]}
            (root / "valid.json").write_text(json.dumps(valid))
            result = build_character_rig(root / "atlas.png", root / "valid.json", root / "valid")
            self.assertEqual(result["character"]["rig"][1]["parent"], "torso")

            cyclic = {"character_id": "hero", "parts": [
                {"id": "torso", "rect": [2, 2, 14, 14], "parent": "head"},
                {"id": "head", "rect": [20, 2, 14, 14], "parent": "torso"},
            ]}
            (root / "cycle.json").write_text(json.dumps(cyclic))
            with self.assertRaisesRegex(RigAuthoringError, "parent cycle"):
                build_character_rig(root / "atlas.png", root / "cycle.json", root / "cycle")


if __name__ == "__main__":
    unittest.main()
