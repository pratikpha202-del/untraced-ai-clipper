import json
import unittest
from pathlib import Path


class OneSceneFlowProjectTests(unittest.TestCase):
    def test_one_scene_is_five_point_five_seconds_and_uses_locked_rig(self):
        project_path = Path(__file__).resolve().parents[1] / "examples" / "one_scene_test.json"
        project = json.loads(project_path.read_text(encoding="utf-8"))
        self.assertEqual(len(project["scenes"]), 1)
        scene = project["scenes"][0]
        self.assertAlmostEqual(scene["duration"], 5.5)
        sprite = scene["sprites"][0]
        self.assertEqual(sprite["character_id"], "hero_rig_v1")
        self.assertEqual(project["characters"]["hero_rig_v1"]["identity_lock"], True)
        part_ids = {part["id"] for part in project["characters"]["hero_rig_v1"]["rig"]}
        self.assertLessEqual(set(sprite["part_motion"]), part_ids)
        self.assertEqual(scene["background"], "assets/rainy_city_night.png")


if __name__ == "__main__":
    unittest.main()
