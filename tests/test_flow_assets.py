import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from services.flow_assets import sync_flow_assets


class FlowAssetSyncTests(unittest.TestCase):
    def _make_manifest(self, root, scenes):
        path = Path(root) / "exports" / "flow_connector_manifest.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({
            "project_id": Path(root).name,
            "status": "images_uploaded",
            "scenes": scenes,
        }), encoding="utf-8")
        return path

    def test_sync_downloads_all_images_from_expected_project_prefix(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "project-123"
            root.mkdir()
            scenes = [{
                "scene": 1,
                "filename": "scene_001.png",
                "status": "uploaded",
                "image_key": "projects/project-123/flow_images/scene_001.png",
            }]
            manifest = self._make_manifest(root, scenes)

            def fake_download(key, target):
                if key.endswith("flow_connector_manifest.json"):
                    Path(target).write_text(manifest.read_text(encoding="utf-8"), encoding="utf-8")
                else:
                    Path(target).write_bytes(b"image")

            with patch("services.flow_assets.storage_configured", return_value=True), \
                 patch("services.flow_assets.download_file", side_effect=fake_download):
                result = sync_flow_assets(str(root))

            self.assertEqual(result["scene_count"], 1)
            self.assertTrue((root / "flow_images" / "scene_001.png").is_file())

    def test_sync_refuses_partial_manifest(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "project-123"
            root.mkdir()
            manifest = self._make_manifest(root, [{
                "scene": 1, "filename": "scene_001.png",
                "status": "failed", "image_key": None,
            }])

            def fake_download(key, target):
                Path(target).write_text(manifest.read_text(encoding="utf-8"), encoding="utf-8")

            with patch("services.flow_assets.storage_configured", return_value=True), \
                 patch("services.flow_assets.download_file", side_effect=fake_download):
                with self.assertRaises(RuntimeError):
                    sync_flow_assets(str(root))

    def test_sync_rejects_image_key_from_another_project(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "project-123"
            root.mkdir()
            manifest = self._make_manifest(root, [{
                "scene": 1, "filename": "scene_001.png",
                "status": "uploaded",
                "image_key": "projects/other-project/flow_images/scene_001.png",
            }])

            def fake_download(key, target):
                Path(target).write_text(manifest.read_text(encoding="utf-8"), encoding="utf-8")

            with patch("services.flow_assets.storage_configured", return_value=True), \
                 patch("services.flow_assets.download_file", side_effect=fake_download):
                with self.assertRaises(ValueError):
                    sync_flow_assets(str(root))


if __name__ == "__main__":
    unittest.main()
