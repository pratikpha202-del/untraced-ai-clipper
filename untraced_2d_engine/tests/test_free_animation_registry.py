import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class FreeAnimationRegistryTests(unittest.TestCase):
    def test_free_animation_registry_keeps_owned_engine_primary(self):
        registry = json.loads((ROOT / "free_animation_backends.json").read_text(encoding="utf-8"))
        tools = {item["id"]: item for item in registry["free_animation_tools"]}
        self.assertTrue(tools["untraced-native"]["enabled_by_default"])
        self.assertEqual(tools["untraced-native"]["role"], "primary_runtime_animation")
        self.assertFalse(tools["blender-grease-pencil"]["enabled_by_default"])
        self.assertIn("google_flow_for_animation", registry["motion_gap_policy"]["never"])
        self.assertTrue(registry["motion_gap_policy"]["block_render_if_unresolved"])

    def test_cc0_animation_discovery_is_not_blanket_license_approval(self):
        registry = json.loads((ROOT / "free_animation_backends.json").read_text(encoding="utf-8"))
        itch = next(item for item in registry["asset_discovery"] if item["id"] == "itch-animated-cc0")
        self.assertEqual(itch["license_gate"], "verify_individual_pack_page_and_archive")


if __name__ == "__main__":
    unittest.main()
