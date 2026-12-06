import hashlib
import json
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from PIL import Image

from untraced_2d_engine.scene_asset_workflow import (
    SceneAssetWorkflowError, plan_scene_assets,
)


class SceneAssetWorkflowTests(unittest.TestCase):
    def _bundle(self, root, filename, role, *, clips=None, license_status="approved"):
        bundle = root / "bundles" / "sample"
        bundle.mkdir(parents=True, exist_ok=True)
        image_path = bundle / filename
        image_path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGBA", (4, 4)).save(image_path)
        digest = hashlib.sha256(image_path.read_bytes()).hexdigest()
        manifest = {
            "pack_id": "sample", "license_status": license_status, "license_id": "CC0-1.0",
            "files": [{"path": filename, "sha256": digest, "role_candidate": role}],
            "animation_clips": clips or {},
        }
        (bundle / "untraced_bundle_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        return bundle

    def test_reuses_licensed_background_and_queues_only_missing_animation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "assets"
            self._bundle(root, "background/haunted_room.png", "background_candidate")
            result = plan_scene_assets({
                "story_type": "horror", "visual_style": "2D anime", "scenes": [{
                    "description": "A researcher enters a haunted room",
                    "assets_needed": [
                        {"role": "background", "tags": ["haunted", "room"]},
                        {"role": "animation", "tags": ["researcher", "walk"], "duration_seconds": 4,
                         "motion_brief": "slow cautious walk"},
                    ],
                }],
            }, root)
            self.assertEqual(result["resolved_scenes"][0]["assets"][0]["source"], "licensed_bundle")
            self.assertEqual(result["resolved_scenes"][0]["assets"][1]["source"], "engine_motion_queue")
            self.assertEqual(len(result["flow_requests"]), 0)
            self.assertEqual(len(result["engine_motion_jobs"]), 1)
            self.assertEqual(result["engine_motion_jobs"][0]["provider"], "untraced_2d_engine")
            self.assertFalse(result["render_ready"])

    def test_unapproved_bundle_is_not_used_and_becomes_flow_gap(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "assets"
            self._bundle(root, "background/haunted_room.png", "background_candidate", license_status="quarantine")
            result = plan_scene_assets({
                "story_type": "horror", "scenes": [{
                    "description": "Empty room", "assets_needed": [{"role": "background", "tags": ["haunted", "room"]}],
                }],
            }, root)
            self.assertEqual(result["flow_requests"][0]["provider"], "google_flow")
            self.assertTrue(result["flow_requests"][0]["prompt"].startswith("Create one still background image"))


    def test_missing_background_uses_download_only_when_explicitly_enabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "assets"
            def fallback(remote, candidates, output, **kwargs):
                self.assertTrue(kwargs["allow_download_fallback"])
                self.assertEqual(kwargs["required_role"], "background")
                self.assertEqual(kwargs["required_tags"], ["haunted", "room"])
                self._bundle(root, "background/haunted_room.png", "background_candidate")
                return {"status": "downloaded_imported", "path": str(root / "bundles" / "sample")}
            with patch("untraced_2d_engine.scene_asset_workflow.route_asset_delivery", side_effect=fallback):
                result = plan_scene_assets({
                    "story_type": "horror", "scenes": [{
                        "description": "Empty haunted room",
                        "assets_needed": [{"role": "background", "tags": ["haunted", "room"]}],
                    }],
                }, root, allow_download_fallback=True)
            self.assertEqual(result["resolved_scenes"][0]["assets"][0]["source"], "licensed_bundle")
            self.assertEqual(result["asset_fallbacks"][0]["result"]["status"], "downloaded_imported")
            self.assertEqual(result["flow_requests"], [])

    def test_download_is_not_attempted_by_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "assets"
            with patch("untraced_2d_engine.scene_asset_workflow.route_asset_delivery") as route:
                result = plan_scene_assets({
                    "scenes": [{
                        "description": "A room",
                        "assets_needed": [{"role": "background", "tags": ["room"]}],
                    }],
                }, root)
            route.assert_not_called()
            self.assertEqual(result["flow_requests"][0]["provider"], "google_flow")
            self.assertEqual(result["asset_fallbacks"], [])

    def test_permitted_remote_asset_is_handoff_not_false_render_ready(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "assets"
            with patch("untraced_2d_engine.scene_asset_workflow.route_asset_delivery",
                       return_value={"status": "remote_ready", "url": "https://cdn.example.org/room.png"}):
                result = plan_scene_assets({
                    "scenes": [{
                        "description": "A room",
                        "assets_needed": [{
                            "role": "background", "tags": ["room"],
                            "remote_result": {"status": "remote_ready", "url": "https://cdn.example.org/room.png",
                                              "embed_permitted": True},
                        }],
                    }],
                }, root)
            self.assertEqual(result["resolved_scenes"][0]["status"], "waiting_for_remote_renderer")
            self.assertEqual(result["remote_handoffs"][0]["url"], "https://cdn.example.org/room.png")
            self.assertFalse(result["render_ready"])
            self.assertEqual(result["flow_requests"], [])

    def test_missing_requirement_list_is_not_guessed(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(SceneAssetWorkflowError, "assets_needed"):
                plan_scene_assets({"scenes": [{"description": "Someone walks"}]}, Path(tmp))

    def test_hash_mismatch_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "assets"
            bundle = self._bundle(root, "background/room.png", "background_candidate")
            (bundle / "background/room.png").write_bytes(b"tampered")
            with self.assertRaisesRegex(SceneAssetWorkflowError, "hash mismatch"):
                plan_scene_assets({
                    "scenes": [{"description": "Room", "assets_needed": [{"role": "background", "tags": ["room"]}]}]
                }, root)


if __name__ == "__main__":
    unittest.main()
