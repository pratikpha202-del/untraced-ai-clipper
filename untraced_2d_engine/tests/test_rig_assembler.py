import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw

from untraced_2d_engine.character_asset_pipeline import REQUIRED_CHARACTER_ASSET_PARTS
from untraced_2d_engine.engine import _apply_rig_ik, _draw, _resolve_rig_transforms
from untraced_2d_engine.rig_assembler import (
    RigAssemblyError,
    build_character_rig_layout,
    validate_assembled_character_rig,
)


class RigAssemblerTests(unittest.TestCase):
    @staticmethod
    def create_parts(root):
        sizes = {
            "head": (90, 110), "torso": (100, 160),
            "left_upper_arm": (35, 100), "left_lower_arm": (30, 95), "left_hand": (30, 35),
            "right_upper_arm": (35, 100), "right_lower_arm": (30, 95), "right_hand": (30, 35),
            "left_upper_leg": (45, 110), "left_lower_leg": (40, 100), "left_foot": (70, 30),
            "right_upper_leg": (45, 110), "right_lower_leg": (40, 100), "right_foot": (70, 30),
            "eyes": (45, 15), "mouth": (25, 10),
        }
        for part_id in REQUIRED_CHARACTER_ASSET_PARTS:
            width, height = sizes[part_id]
            image = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
            draw = ImageDraw.Draw(image)
            left, top = (256 - width) // 2, (256 - height) // 2
            draw.rectangle((left, top, left + width - 1, top + height - 1), fill=(180, 90, 70, 255))
            image.save(root / (part_id + ".png"))

    def test_builds_engine_ready_hierarchical_sixteen_part_rig(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.create_parts(root)
            layout = build_character_rig_layout("CHAR_01", root)
            self.assertEqual(layout["character_id"], "CHAR_01")
            self.assertTrue(layout["identity_lock"])
            self.assertEqual(len(layout["rig"]), 20)
            self.assertEqual(len(layout["ik_chains"]), 4)
            self.assertEqual(layout["rig_layout"]["helper_anchor_count"], 4)
            by_id = {part["id"]: part for part in layout["rig"]}
            self.assertEqual(by_id["left_upper_arm"]["parent"], "left_shoulder_anchor")
            self.assertEqual(by_id["left_lower_arm"]["parent"], "left_upper_arm")
            self.assertEqual(by_id["left_hand"]["parent"], "left_lower_arm")
            self.assertEqual(by_id["head"]["parent"], "torso")
            self.assertTrue(by_id["left_shoulder_anchor"]["constraints"]["helper_anchor"])
            self.assertEqual(by_id["eyes"]["parent"], "head")
            self.assertTrue(all(part["asset"] == part["id"] + ".png" for part in layout["rig"] if part["id"] in REQUIRED_CHARACTER_ASSET_PARTS))
            self.assertTrue(all(part["asset"] == "torso.png" for part in layout["rig"] if part.get("constraints", {}).get("helper_anchor")))
            manifest = {
                "character_id": "CHAR_01",
                "identity_lock": True,
                "rig": layout["rig"],
                "ik_chains": layout["ik_chains"],
                "rig_layout": layout["rig_layout"],
            }
            manifest_path = root / "character_asset_manifest.json"
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            qc = validate_assembled_character_rig(manifest_path, root)
            self.assertTrue(qc["complete"])
            self.assertEqual(qc["parts"], 20)
            self.assertEqual(qc["required_parts"], 16)

    def test_assembled_rig_resolves_in_the_actual_animation_engine(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.create_parts(root)
            layout = build_character_rig_layout("CHAR_01", root)
            root_state = {"x": 540.0, "y": 600.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}
            resolved = _resolve_rig_transforms(layout["rig"], {}, 0.0, root_state)
            self.assertEqual(len(resolved), 20)
            self.assertIn("head", resolved)
            self.assertIn("left_hand", resolved)
            motions = _apply_rig_ik(layout["rig"], {}, 0.0, root_state, layout["ik_chains"])
            self.assertIsInstance(motions, dict)

    def test_engine_skips_joint_anchors_when_drawing_art_layers(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.create_parts(root)
            layout = build_character_rig_layout("CHAR_01", root)
            characters = {"CHAR_01": {"identity_lock": True, "rig": layout["rig"], "ik_chains": layout["ik_chains"]}}
            sprite = {"character_id": "CHAR_01", "x": 200, "y": 200, "scale": 1, "rotation": 0}
            canvas = Image.new("RGBA", (400, 400), (0, 0, 0, 0))
            drawn_assets = []

            def record_draw(target, asset_root, asset_name, *args, **kwargs):
                drawn_assets.append(asset_name)

            with patch("untraced_2d_engine.engine._draw_layer", side_effect=record_draw):
                _draw(canvas, root, sprite, 0.0, characters)
            self.assertEqual(len(drawn_assets), 16)
            self.assertEqual(drawn_assets.count("torso.png"), 1)

    def test_rejects_missing_rig_layer(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.create_parts(root)
            (root / "left_hand.png").unlink()
            with self.assertRaisesRegex(RigAssemblyError, "incomplete"):
                build_character_rig_layout("CHAR_01", root)

    def test_rejects_opaque_rig_layer(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.create_parts(root)
            Image.new("RGB", (64, 64), (200, 200, 200)).save(root / "head.png")
            with self.assertRaisesRegex(RigAssemblyError, "genuine transparency"):
                build_character_rig_layout("CHAR_01", root)


if __name__ == "__main__":
    unittest.main()
