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

if __name__ == "__main__":
    unittest.main()
