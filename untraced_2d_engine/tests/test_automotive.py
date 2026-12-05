import unittest
from untraced_2d_engine.automotive import detect_vehicle_type, vehicle_dynamics, vehicle_part_motion, VEHICLE_SPECS
class AutomotiveTests(unittest.TestCase):
 def test_vehicle_detection_and_wheel_kinematics(self):
  self.assertEqual(detect_vehicle_type("A motorcycle on wet road"),"motorcycle")
  d=vehicle_dynamics("car",12,wetness=0.8)
  self.assertGreater(d["wheel_angular_velocity_rad_s"],0)
  self.assertLess(d["tire_grip_factor"],1)
 def test_steering_changes_yaw_and_suspension_responds_to_bump(self):
  straight=vehicle_dynamics("car",10,0,0,0); turn=vehicle_dynamics("car",10,15,0.08,0)
  self.assertNotEqual(straight["yaw_rate_rad_s"],turn["yaw_rate_rad_s"])
  self.assertGreater(turn["suspension_displacement_m"],0)
 def test_motorcycle_rig_includes_rider_and_articulated_posture(self):
  import tempfile
  from pathlib import Path
  from untraced_2d_engine.automotive import build_vehicle_rig
  with tempfile.TemporaryDirectory() as temp:
   rig=build_vehicle_rig(Path(temp),"bike","motorcycle")
  ids={part["id"] for part in rig}
  self.assertTrue({"rider_torso","rider_helmet","rider_arm","rider_leg","wheel_0","wheel_1"}.issubset(ids))
  motion=vehicle_part_motion("motorcycle",8,2,12)
  self.assertIn("rider_torso",motion)
  self.assertIn("rider_helmet",motion)
  self.assertEqual({key["y"] for key in motion["rider_helmet"]["keyframes"]},{-210})
 def test_motorcycle_lean_tracks_speed_radius_and_road_bank(self):
  from untraced_2d_engine.automotive import motorcycle_cornering_dynamics
  slow=motorcycle_cornering_dynamics(5,40)
  fast=motorcycle_cornering_dynamics(10,40)
  banked=motorcycle_cornering_dynamics(10,40,road_bank_degrees=8)
  self.assertGreater(fast["required_lean_degrees"],slow["required_lean_degrees"])
  self.assertLess(banked["lean_relative_to_road_degrees"],fast["lean_relative_to_road_degrees"])
  self.assertGreater(fast["wheel_angular_velocity_rad_s"],0)
  wet=motorcycle_cornering_dynamics(10,20,wetness=1)
  self.assertGreater(wet["grip_utilization"],motorcycle_cornering_dynamics(10,20)["grip_utilization"])
  self.assertFalse(wet["within_grip_limit"])

 def test_motorcycle_cornering_rejects_invalid_radius(self):
  from untraced_2d_engine.automotive import motorcycle_cornering_dynamics
  with self.assertRaisesRegex(ValueError,"turn_radius_m"):
   motorcycle_cornering_dynamics(10,0)

 def test_motorcycle_cornering_lean_uses_speed_and_road_bank(self):
  from untraced_2d_engine.automotive import motorcycle_cornering_dynamics
  slow=motorcycle_cornering_dynamics(5,40)
  fast=motorcycle_cornering_dynamics(10,40)
  banked=motorcycle_cornering_dynamics(10,40,road_bank_degrees=8)
  self.assertGreater(fast["required_lean_degrees"],slow["required_lean_degrees"])
  self.assertLess(banked["lean_relative_to_road_degrees"],fast["lean_relative_to_road_degrees"])
  wet=motorcycle_cornering_dynamics(10,20,wetness=1)
  dry=motorcycle_cornering_dynamics(10,20,wetness=0)
  self.assertGreater(wet["grip_utilization"],dry["grip_utilization"])
  self.assertFalse(wet["within_grip_limit"])

 def test_motorcycle_cornering_rejects_nonpositive_radius(self):
  from untraced_2d_engine.automotive import motorcycle_cornering_dynamics
  with self.assertRaisesRegex(ValueError,"turn_radius_m"):
   motorcycle_cornering_dynamics(10,0)

 def test_wheel_rotation_is_animated(self):
  motion=vehicle_part_motion("motorcycle",8,2,12)
  self.assertGreater(motion["wheel_0"]["keyframes"][-1]["rotation"],0)
