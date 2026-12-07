import tempfile
import unittest
from pathlib import Path

from services.timeline_preview import TimelinePlanError, build_timeline_preview


class TimelinePreviewTests(unittest.TestCase):
    def test_builds_ordered_tracks_and_total_duration(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "scene_001.png").write_bytes(b"image")
            project = {
                "project_id": "film-a",
                "scenes": [
                    {"id": "scene_001", "duration_seconds": 6, "filename": "scene_001.png",
                     "narration_beat": "Opening line"},
                    {"id": "scene_002", "duration_seconds": 8, "narration": "Closing line"},
                ],
                "music_path": "music/theme.mp3",
            }
            report = build_timeline_preview(project, root)
        self.assertEqual(report["duration_seconds"], 14)
        self.assertEqual(report["scene_count"], 2)
        tracks = {track["track_id"]: track for track in report["tracks"]}
        self.assertEqual(tracks["visual"]["clips"][1]["start_seconds"], 6)
        self.assertEqual(tracks["visual"]["clips"][0]["asset_status"], "available")
        self.assertEqual(len(tracks["narration"]["clips"]), 2)
        self.assertEqual(len(tracks["subtitles"]["clips"]), 2)
        self.assertEqual(tracks["music"]["clips"][0]["asset_status"], "missing")

    def test_rejects_missing_or_invalid_scene_timing(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaisesRegex(TimelinePlanError, "duration_seconds"):
                build_timeline_preview({"scenes": [{"id": "scene_1"}]}, temp)
            with self.assertRaises(TimelinePlanError):
                build_timeline_preview({"scenes": [{"duration_seconds": float("nan")}]}, temp)

    def test_rejects_empty_scene_plan(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(TimelinePlanError):
                build_timeline_preview({"scenes": []}, temp)


if __name__ == "__main__":
    unittest.main()
