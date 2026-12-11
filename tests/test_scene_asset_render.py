import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from services.scene_asset_render import (
    SceneAssetRenderHandoffError,
    prepare_scene_images_from_asset_plan,
)


class SceneAssetRenderHandoffTests(unittest.TestCase):
    def _project(self, root: Path):
        (root / "flow_images").mkdir()
        (root / "assets" / "drive_library").mkdir(parents=True)
        Image.new("RGB", (12, 8), "navy").save(
            root / "assets" / "drive_library" / "forest.png"
        )
        (root / "project.json").write_text(json.dumps({
            "scenes": [
                {"scene": 1, "filename": "scene_001.png"},
                {"scene": 2, "filename": "scene_002.png"},
            ]
        }), encoding="utf-8")
        (root / "scene_asset_plan.json").write_text(json.dumps({
            "resolved_scenes": [
                {"assets": [{
                    "role": "background",
                    "source": "user_drive_library",
                    "asset": {
                        "path": str(root / "assets" / "drive_library" / "forest.png"),
                        "license_id": "USER_SUPPLIED_UNVERIFIED",
                    },
                }]},
                {"assets": [{
                    "role": "animation",
                    "source": "engine_motion_queue",
                    "job_id": "scene-002-motion-01",
                }]},
            ]
        }), encoding="utf-8")

    def test_copies_only_real_still_backgrounds_and_reports_motion_gap(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._project(root)
            result = prepare_scene_images_from_asset_plan(root)
            self.assertEqual(result["copied"], 1)
            self.assertEqual(result["missing"], [2])
            self.assertTrue((root / "flow_images" / "scene_001.png").is_file())
            self.assertFalse((root / "flow_images" / "scene_002.png").exists())
            saved = json.loads((root / "scene_asset_render_handoff.json").read_text())
            self.assertEqual(saved["status"], "partial_still_image_inputs")

    def test_existing_imported_image_is_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._project(root)
            Image.new("RGB", (5, 5), "red").save(root / "flow_images" / "scene_001.png")
            result = prepare_scene_images_from_asset_plan(root, prefer_existing=True)
            self.assertEqual(result["copied"], 0)
            self.assertEqual(result["kept_existing"], 1)
            with Image.open(root / "flow_images" / "scene_001.png") as image:
                self.assertEqual(image.getpixel((0, 0)), (255, 0, 0))

    def test_rejects_scene_count_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._project(root)
            plan = json.loads((root / "scene_asset_plan.json").read_text())
            plan["resolved_scenes"].pop()
            (root / "scene_asset_plan.json").write_text(json.dumps(plan))
            with self.assertRaisesRegex(SceneAssetRenderHandoffError, "scene count"):
                prepare_scene_images_from_asset_plan(root)


if __name__ == "__main__":
    unittest.main()
