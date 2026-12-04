import json
import tempfile
import unittest
from pathlib import Path

from untraced_2d_engine.examples.build_pratu_rutuja_college_scene import (
    DURATIONS,
    FPS,
    TOTAL_DURATION,
    build_project,
)


class PratuRutujaCollegeSceneTests(unittest.TestCase):
    def test_builder_creates_full_vertical_six_beat_project(self):
        with tempfile.TemporaryDirectory() as temp:
            project_path = build_project(temp)
            project = json.loads(project_path.read_text(encoding="utf-8"))
            self.assertEqual(project["fps"], 60)
            self.assertEqual(project["aspect_ratio"], "9:16")
            self.assertEqual(len(project["scenes"]), 6)
            self.assertAlmostEqual(sum(s["duration"] for s in project["scenes"]), 48.0)
            self.assertEqual(project["image_generation_provider"], "none")
            for scene in project["scenes"]:
                self.assertTrue((project_path.parent / scene["background"]).is_file())

    def test_motorcycle_scene_uses_both_named_character_rigs_as_pillion_pair(self):
        with tempfile.TemporaryDirectory() as temp:
            project_path = build_project(temp)
            project = json.loads(project_path.read_text(encoding="utf-8"))
            scene = project["scenes"][0]
            self.assertEqual(len(scene["sprites"]), 1)
            bike = scene["sprites"][0]
            self.assertEqual(bike["motion_model"], "automotive_wheel_kinematics")
            rig = project["characters"][bike["character_id"]]["rig"]
            part_ids = {part["id"] for part in rig}
            self.assertIn("riders", part_ids)
            self.assertIn("wheel_0", part_ids)
            self.assertIn("wheel_1", part_ids)
            self.assertTrue(set(bike.get("part_motion", {})).issubset(part_ids))
            self.assertIn("riders", bike.get("part_motion", {}))
            self.assertTrue(project["characters"]["pratu"]["identity_lock"])
            self.assertTrue(project["characters"]["rutuja"]["identity_lock"])
            rider_asset = project["characters"][bike["character_id"]]["rig"][
                next(i for i, part in enumerate(rig) if part["id"] == "riders")
            ]["asset"]
            self.assertTrue((project_path.parent / rider_asset).is_file())

    def test_dismount_and_cafeteria_scenes_keep_characters_separate(self):
        with tempfile.TemporaryDirectory() as temp:
            project_path = build_project(temp)
            project = json.loads(project_path.read_text(encoding="utf-8"))
            walk = project["scenes"][2]
            self.assertEqual({s["character_id"] for s in walk["sprites"]}, {"pratu", "rutuja"})
            self.assertFalse(any(s.get("motion_model") == "automotive_wheel_kinematics" for s in walk["sprites"]))
            for sprite in walk["sprites"]:
                self.assertGreater(sprite["keyframes"][-1]["x"], sprite["keyframes"][0]["x"])
            cafe = project["scenes"][4]
            self.assertEqual({s["character_id"] for s in cafe["sprites"]}, {"pratu", "rutuja"})


    def test_rider_seat_alignment_and_cafeteria_sitting_pose(self):
        with tempfile.TemporaryDirectory() as temp:
            project_path = build_project(temp)
            project = json.loads(project_path.read_text(encoding="utf-8"))
            ride = project["scenes"][0]
            bike = ride["sprites"][0]
            rig = project["characters"][bike["character_id"]]["rig"]
            parts = {part["id"]: part for part in rig}
            self.assertIn("riders", parts)
            self.assertEqual(parts["riders"]["pivot"], [260, 390])
            cafe = project["scenes"][4]
            for sprite in cafe["sprites"]:
                self.assertEqual(sprite["y"], 1600)
                self.assertEqual(sprite["part_motion"]["left_thigh"]["keyframes"][0]["rotation"], -68)
                self.assertEqual(sprite["part_motion"]["left_shin"]["keyframes"][0]["rotation"], 68)

if __name__ == "__main__":
    unittest.main()
