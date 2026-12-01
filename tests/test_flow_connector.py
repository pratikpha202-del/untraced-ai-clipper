import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.flow_connector import (\n    read_manifest, _image_files, _ensure_flow_characters,\n    _scene_flow_characters, _flow_character_name,\n)


class FlowConnectorTests(unittest.TestCase):
    def test_read_manifest_requires_valid_project_and_scenes(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "project.json"
            path.write_text(json.dumps({
                "project_id": "test-project",
                "scenes": [{"scene": 1, "filename": "scene_001.png", "prompt": "a scene"}],
            }), encoding="utf-8")
            result = read_manifest(path)
            self.assertEqual(result["project_id"], "test-project")

    def test_read_manifest_rejects_path_traversal_project_id(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "project.json"
            path.write_text(json.dumps({
                "project_id": "../outside",
                "scenes": [{"scene": 1, "filename": "scene_001.png", "prompt": "a scene"}],
            }), encoding="utf-8")
            with self.assertRaises(ValueError):
                read_manifest(path)

    def test_read_manifest_rejects_missing_prompt(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "project.json"
            path.write_text(json.dumps({
                "project_id": "test-project",
                "scenes": [{"scene": 1, "filename": "scene_001.png", "prompt": " "}],
            }), encoding="utf-8")
            with self.assertRaises(ValueError):
                read_manifest(path)

    def test_image_files_only_returns_supported_images(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            (folder / "one.png").write_bytes(b"png")
            (folder / "metadata.json").write_text("{}")
            (folder / "two.webp").write_bytes(b"webp")
            self.assertEqual({p.name for p in _image_files(folder)}, {"one.png", "two.webp"})


if __name__ == "__main__":
    unittest.main()
