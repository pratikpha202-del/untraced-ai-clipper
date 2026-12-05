import json
import tempfile
import unittest
from pathlib import Path
from untraced_2d_engine.engine import render_project
from untraced_2d_engine.procedural_art import build_image_less_project

class EnvironmentVehicleIntegrationTests(unittest.TestCase):
 def test_rainy_road_bike_scene_compiles_weather_and_articulated_vehicle(self):
  source={"title":"Monsoon ride","fps":2,"characters":{"rider":{"description":"medium skin rider wearing a blue rain jacket"}},
   "scenes":[{"id":"monsoon-bike","duration_seconds":2,
    "visual_description":"A motorcycle riding along a wet road in heavy rain, fog and strong wind at night",
    "action":"The rider watches the motorcycle pass","character_ids":["rider"],"steering_degrees":15,"turn_radius_m":18}]}
  with tempfile.TemporaryDirectory() as temp:
   root=Path(temp); project=build_image_less_project(source,root); scene=project["scenes"][0]
   self.assertGreater(scene["environment"]["rain_intensity"],0.8)
   self.assertGreater(scene["environment"]["ground_wetness"],0.5)
   self.assertGreater(scene["effects"]["tire_spray"]["intensity"],0)
   self.assertEqual(len(scene["effects"]["tire_spray"]["wheels"]),2)
   self.assertEqual(scene["vehicle_dynamics"]["vehicle_type"],"motorcycle")
   self.assertGreater(scene["vehicle_dynamics"]["required_lean_degrees"],0)
   self.assertGreater(scene["vehicle_dynamics"]["grip_utilization"],0)
   vehicle=next(s for s in scene["sprites"] if s["motion_model"]=="automotive_wheel_kinematics")
   rig=project["characters"][vehicle["character_id"]]["rig"]
   self.assertIn("wheel_0",{p["id"] for p in rig})
   rig_ids={p["id"] for p in rig}
   self.assertTrue({"rider_torso","rider_helmet","rider_arm","rider_leg"}.issubset(rig_ids))
   self.assertIn("rider_torso",vehicle["part_motion"])
   from PIL import Image
   background=Image.open(root/scene["background"]).convert("RGB")
   self.assertNotEqual(background.getpixel((20,900)),background.getpixel((20,500)))
   self.assertGreater(vehicle["part_motion"]["wheel_0"]["keyframes"][-1]["rotation"],0)
   path=root/"project.json"; path.write_text(json.dumps(project),encoding="utf-8")
   result=render_project(path,root/"frames",aspect="9:16",fps=2)
   self.assertEqual(result["frames"],4)
   self.assertTrue((root/"frames"/"frame_000003.png").is_file())

 def test_snow_and_lightning_effects_reach_renderer(self):
        source={"title":"Winter storm","fps":2,"characters":{},
                "scenes":[{"id":"snow-lightning","duration_seconds":1,
                "visual_description":"heavy snow during a thunder and lightning storm at night",
                "action":"snow falls in strong wind","character_ids":[]}]}
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            project=build_image_less_project(source,root)
            scene=project["scenes"][0]
            self.assertIn("snow",scene["effects"])
            self.assertIn("lightning",scene["effects"])
            path=root/"project.json"; path.write_text(json.dumps(project),encoding="utf-8")
            result=render_project(path,root/"frames",aspect="9:16",fps=2)
            self.assertEqual(result["frames"],2)
            self.assertTrue((root/"frames"/"frame_000001.png").is_file())

if __name__=="__main__": unittest.main()
