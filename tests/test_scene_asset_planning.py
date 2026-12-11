import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from services.scene_asset_planning import build_project_scene_asset_plan


class SceneAssetPlanningBridgeTests(unittest.TestCase):
    def test_drive_background_is_used_only_after_explicit_rights_confirmation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "assets" / "drive_library").mkdir(parents=True)
            Image.new("RGB", (8, 8), "navy").save(
                root / "assets" / "drive_library" / "haunted_forest_background.png"
            )
            (root / "assets" / "drive_library" / "drive_assets_manifest.json").write_text(
                json.dumps({
                    "schema_version": 1,
                    "source": "google_drive",
                    "project_id": root.name,
                    "assets": [{
                        "drive_file_id": "drive-file-1",
                        "name": "haunted_forest_background.png",
                        "mime_type": "image/png",
                        "local_path": "assets/drive_library/haunted_forest_background.png",
                        "role": "background_reference",
                    }],
                }),
                encoding="utf-8",
            )
            (root / "project.json").write_text(
                json.dumps({
                    "topic": "haunted forest mystery",
                    "scenes": [{
                        "scene": 1,
                        "narration_beat": "A traveler enters a haunted forest at night.",
                        "prompt": "cinematic forest",
                    }],
                }),
                encoding="utf-8",
            )

            with self.assertRaisesRegex(Exception, "permission for the intended commercial use"):
                build_project_scene_asset_plan(root, include_user_drive_assets=True)

            result = build_project_scene_asset_plan(
                root,
                include_user_drive_assets=True,
                user_confirms_drive_asset_rights=True,
            )
            self.assertEqual(
                result["resolved_scenes"][0]["assets"][0]["source"],
                "user_drive_library",
            )
            self.assertTrue(result["render_ready"])  # All requested background needs are resolved; this is not a final video-render claim.
            saved = json.loads((root / "project.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["scene_asset_plan_summary"]["drive_asset_matches"], 1)

    def test_missing_drive_assets_remain_free_image_requests(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "project.json").write_text(
                json.dumps({
                    "topic": "quiet mountain village",
                    "scenes": [{
                        "scene": 1,
                        "narration_beat": "A quiet mountain village wakes at dawn.",
                    }],
                }),
                encoding="utf-8",
            )
            result = build_project_scene_asset_plan(root)
            self.assertEqual(len(result["flow_requests"]), 1)
            self.assertEqual(result["flow_requests"][0]["provider"], "google_flow")
            self.assertEqual(result["engine_motion_jobs"], [])


if __name__ == "__main__":
    unittest.main()
