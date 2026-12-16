"""Regression tests for reusable story narration/scene timing alignment."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from services.story_scene_timing import StorySceneTimingError, reconcile_scene_durations


class StorySceneTimingTests(unittest.TestCase):
    def test_missing_timing_is_distributed_across_all_scenes_not_final_hold(self):
        scenes = [
            {"id": f"scene_{i:03d}", "duration": 6, "narration": " ".join(["कथा"] * (i + 2))}
            for i in range(17)
        ]
        report = reconcile_scene_durations(scenes, 167.649)
        durations = [scene["duration"] for scene in scenes]
        self.assertEqual(report["status"], "reconciled")
        self.assertAlmostEqual(sum(durations), 167.649, places=3)
        self.assertLessEqual(max(durations), 12.0)
        self.assertGreater(durations[-1], 1.25)
        self.assertLessEqual(abs(durations[-1] - durations[-2]), 3)

    def test_aligned_total_with_overlong_final_scene_is_rebalanced(self):
        # Regression from a real production: 16 six-second shots followed by
        # a ~71-second final shot even though the total already matched narration.
        scenes = [
            {"id": f"scene_{i:03d}", "duration": 6, "narration": "कथेतील पुढचा भाग"}
            for i in range(16)
        ]
        scenes.append({"id": "scene_017", "duration": 71.649, "narration": "कथेचा शेवट"})
        report = reconcile_scene_durations(scenes, 167.649)
        durations = [scene["duration"] for scene in scenes]
        self.assertEqual(report["status"], "reconciled")
        self.assertTrue(report["overlong_scene_rebalanced"])
        self.assertAlmostEqual(sum(durations), 167.649, places=3)
        self.assertLessEqual(max(durations), 12.0)
        self.assertLess(durations[-1], 12.0)

    def test_scene_duration_is_weighted_by_spoken_text(self):
        scenes = [
            {"duration": 6, "narration": "एक दोन"},
            {"duration": 6, "narration": "एक दोन तीन चार पाच सहा सात आठ"},
        ]
        reconcile_scene_durations(scenes, 20)
        self.assertGreater(scenes[1]["duration"], scenes[0]["duration"])

    def test_already_aligned_timing_is_preserved(self):
        scenes = [{"duration": 4}, {"duration": 6}]
        report = reconcile_scene_durations(scenes, 10.02)
        self.assertEqual(report["status"], "already_aligned")
        self.assertEqual([scene["duration"] for scene in scenes], [4, 6])

    def test_invalid_audio_duration_is_rejected(self):
        with self.assertRaises(StorySceneTimingError):
            reconcile_scene_durations([{"duration": 6}], 0)

    def test_dialogue_text_contributes_to_scene_weight(self):
        scenes = [
            {"duration": 6, "narration": "एक वाक्य"},
            {"duration": 6, "dialogues": [{"text": " ".join(["संवाद"] * 12)}]},
        ]
        reconcile_scene_durations(scenes, 20)
        self.assertGreater(scenes[1]["duration"], scenes[0]["duration"])

    def test_episode_longer_than_available_scene_slots_reports_unavoidable_long_shots(self):
        scenes = [{"duration": 6, "narration": "एक छोटा भाग"} for _ in range(3)]
        report = reconcile_scene_durations(scenes, 60)
        self.assertTrue(report["unavoidable_long_scenes_due_to_scene_count"])
        self.assertGreater(report["max_scene_seconds"], 12.0)

    def test_invalid_maximum_scene_duration_is_rejected(self):
        with self.assertRaisesRegex(StorySceneTimingError, "Maximum scene duration"):
            reconcile_scene_durations([{"duration": 6}], 10, maximum_scene_seconds=0.5)


if __name__ == "__main__":
    unittest.main()
