"""Tests for the local Google Flow -> private Drive rig bridge."""
from __future__ import annotations

import importlib.util
from pathlib import Path
import unittest

MODULE_PATH = Path(__file__).resolve().parents[1] / "tools" / "flow_rig_connector.py"
SPEC = importlib.util.spec_from_file_location("flow_rig_connector", MODULE_PATH)
FLOW = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(FLOW)


class FlowRigConnectorTests(unittest.TestCase):
    def setUp(self):
        self.character = {
            "id": "CHAR_01",
            "description": "young Indian anime character",
            "face": "soft oval face, dark eyes",
            "hair": "long dark wavy hair",
            "outfit": {"top": "mauve shirt", "trousers": "cream"},
            "palette": {"hair": "#241b19"},
            "identity_anchors": ["same eye spacing", "same hair silhouette"],
            "negative_constraints": ["no costume change"],
        }

    def test_builds_all_sixteen_known_parts(self):
        self.assertEqual(len(FLOW.PARTS), 16)
        self.assertEqual(FLOW.PARTS[0], "head")
        self.assertEqual(FLOW.PARTS[-1], "mouth")

    def test_prompt_contains_locked_identity_and_component(self):
        prompt = FLOW.build_part_prompt(self.character, "left_upper_arm")
        self.assertIn("CHAR_01", prompt)
        self.assertIn("LOCKED IDENTITY", prompt)
        self.assertIn("left upper arm", prompt)
        self.assertIn("RGB(245,245,245)", prompt)
        self.assertIn("identical color in all four corners", prompt)
        self.assertIn("no costume change", prompt)
        self.assertLessEqual(len(prompt), 2048)

    def test_mouth_prompt_requires_isolated_shapes_and_flat_background(self):
        prompt = FLOW.build_part_prompt(self.character, "mouth")
        self.assertIn("isolated mouth sprite only", prompt)
        self.assertIn("neutral, open and closed mouth shapes", prompt)
        self.assertIn("no surrounding face skin", prompt)
        self.assertIn("RGB(245,245,245)", prompt)
        self.assertLessEqual(len(prompt), 2048)

    def test_rejects_unknown_component(self):
        with self.assertRaises(ValueError):
            FLOW.build_part_prompt(self.character, "whole_character")

    def test_rejects_character_without_identity_description(self):
        with self.assertRaises(ValueError):
            FLOW.build_part_prompt({"id": "CHAR_02"}, "head")

    def test_u2net_fallback_is_used_when_flat_background_cutout_rejects(self):
        from PIL import Image
        from unittest.mock import patch
        from untraced_2d_engine.character_auto_generation import CharacterAssetPipelineError
        import sys
        from types import SimpleNamespace
        rgba = Image.new("RGBA", (16, 16), (245, 245, 245, 255))
        cutout = Image.new("RGBA", (16, 16), (20, 30, 40, 255))
        alpha = Image.new("L", (16, 16), 0)
        for y in range(3, 13):
            for x in range(3, 13):
                alpha.putpixel((x, y), 255)
        cutout.putalpha(alpha)
        fake_rembg = SimpleNamespace(new_session=lambda name: {"model": name}, remove=lambda image, session: cutout)
        with patch("untraced_2d_engine.character_auto_generation._remove_edge_connected_neutral_background", side_effect=CharacterAssetPipelineError("uneven background")):
            with patch.dict(sys.modules, {"rembg": fake_rembg}):
                result = FLOW._remove_neutral_background(rgba)
        self.assertLess(result.getchannel("A").getextrema()[0], 255)
        self.assertEqual(result.getchannel("A").getbbox(), (3, 3, 13, 13))

    def test_character_identity_must_be_non_empty(self):
        with self.assertRaises(ValueError):
            FLOW._safe_token("../other-project", "project_id", r"[A-Za-z0-9_-]{16,100}")


if __name__ == "__main__":
    unittest.main()
