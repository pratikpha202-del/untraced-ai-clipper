import json
import tempfile
import unittest
from pathlib import Path

from services.studio_readiness import scan_projects


class StudioReadinessTests(unittest.TestCase):
    def test_empty_project_root_returns_zero_counts(self):
        with tempfile.TemporaryDirectory() as temp:
            report = scan_projects(temp)
        self.assertEqual(report["total"], 0)
        self.assertEqual(report["with_video"], 0)
        self.assertEqual(report["recent"], [])

    def test_scans_project_assets_without_mutating_manifest(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / "project-a"
            (folder / "scripts").mkdir(parents=True)
            (folder / "flow_images").mkdir()
            (folder / "video").mkdir()
            manifest = {
                "project_id": "project-a",
                "topic": "A test story",
                "status": "assets_pending",
                "scenes": [
                    {"scene": 1, "status": "completed"},
                    {"scene": 2, "status": "failed"},
                ],
            }
            manifest_path = folder / "project.json"
            original = json.dumps(manifest, indent=2)
            manifest_path.write_text(original, encoding="utf-8")
            (folder / "scripts" / "narration.txt").write_text("Narration", encoding="utf-8")
            (folder / "flow_images" / "scene_001.png").write_bytes(b"image")
            (folder / "video" / "final.mp4").write_bytes(b"video")

            report = scan_projects(temp)

            self.assertEqual(report["total"], 1)
            self.assertEqual(report["with_script"], 1)
            self.assertEqual(report["with_scenes"], 1)
            self.assertEqual(report["with_images"], 1)
            self.assertEqual(report["with_video"], 1)
            self.assertEqual(report["failed_scenes"], 1)
            self.assertEqual(manifest_path.read_text(encoding="utf-8"), original)

    def test_unreadable_manifest_is_reported_not_crashed(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / "broken"
            folder.mkdir()
            (folder / "project.json").write_text("{not-json", encoding="utf-8")
            report = scan_projects(temp)
        self.assertEqual(report["total"], 0)
        self.assertEqual(report["unreadable_manifests"], 1)


if __name__ == "__main__":
    unittest.main()
