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

    def test_character_identity_must_be_non_empty(self):
        with self.assertRaises(ValueError):
            FLOW._safe_token("../other-project", "project_id", r"[A-Za-z0-9_-]{16,100}")


if __name__ == "__main__":
    unittest.main()
