"""End-to-end contract for the image-less rainy motorcycle scene."""
import tempfile
import unittest
from pathlib import Path

from untraced_2d_engine.procedural_art import build_image_less_project


class RainyMotorcycleSceneTests(unittest.TestCase):
    def test_rain_and_motorcycle_compile_without_image_provider(self):
        source = {
            "fps": 12,
            "characters": {},
            "scenes": [{
                "id": "rainy-bike",
                "duration_seconds": 2,
                "visual_description": "heavy rain at night on a wet road with a motorcycle",
                "action": "motorcycle rides forward through rain",
                "character_ids": [],
            }],
        }
        with tempfile.TemporaryDirectory() as directory:
            project = build_image_less_project(source, Path(directory))
        scene = project["scenes"][0]
        self.assertEqual(project["image_generation_provider"], "none")
        self.assertEqual(scene["vehicle_dynamics"]["vehicle_type"], "motorcycle")
        self.assertGreater(scene["environment"]["rain_intensity"], 0)
        self.assertGreater(scene["vehicle_dynamics"]["wet_tire_spray_factor"], 0)
        self.assertTrue(any(s.get("motion_model") == "automotive_wheel_kinematics"
                            for s in scene["sprites"]))
        motorcycle = next(s for s in scene["sprites"]
                          if s.get("motion_model") == "automotive_wheel_kinematics")
        self.assertEqual(motorcycle["x"], 540)
        self.assertEqual(motorcycle["y"], 1530)
        self.assertEqual(motorcycle["scale"], 1.55)


if __name__ == "__main__":
    unittest.main()
