import json
import tempfile
import unittest
from pathlib import Path

from services.studio_workspace import list_projects, load_project


class StudioWorkspaceTests(unittest.TestCase):
    def test_lists_projects_and_counts_assets_without_mutating_files(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / "project-a"
            (folder / "flow_images").mkdir(parents=True)
            (folder / "video").mkdir()
            (folder / "exports").mkdir()
            manifest = {
                "project_id": "project-a",
                "topic": "Test film",
                "status": "assets_pending",
                "scenes": [{"status": "completed"}, {"status": "failed"}],
            }
            path = folder / "project.json"
            original = json.dumps(manifest, indent=2)
            path.write_text(original, encoding="utf-8")
            (folder / "flow_images" / "scene_001.PNG").write_bytes(b"image")
            (folder / "video" / "preview.mp4").write_bytes(b"video")

            result = list_projects(temp)
            self.assertEqual(len(result), 1)
            self.assertEqual(result[0]["image_count"], 1)
            self.assertEqual(result[0]["video_count"], 1)
            self.assertEqual(result[0]["failed_scenes"], 1)
            self.assertEqual(path.read_text(encoding="utf-8"), original)
            self.assertEqual(load_project("project-a", temp)["topic"], "Test film")

    def test_missing_root_returns_empty_list(self):
        with tempfile.TemporaryDirectory() as temp:
            self.assertEqual(list_projects(str(Path(temp) / "missing")), [])

    def test_invalid_or_missing_project_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(ValueError):
                load_project("../outside", temp)
            with self.assertRaises(FileNotFoundError):
                load_project("missing", temp)

    def test_malformed_manifest_is_skipped(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / "broken"
            folder.mkdir()
            (folder / "project.json").write_text("{bad", encoding="utf-8")
            self.assertEqual(list_projects(temp), [])


if __name__ == "__main__":
    unittest.main()
