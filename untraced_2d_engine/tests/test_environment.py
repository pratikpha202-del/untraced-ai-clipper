import unittest
from untraced_2d_engine.environment import derive_environment, weather_effects, wet_tire_spray, damped_wind_displacement
class EnvironmentTests(unittest.TestCase):
 def test_storm_creates_rain_wind_fog_and_lightning(self):
  env=derive_environment("heavy rain storm with dense fog lightning at night")
  self.assertGreater(env["rain_intensity"],0.8); self.assertTrue(env["lightning"])
  self.assertGreater(env["fog_density"],0.7); self.assertLess(env["visibility"],0.5)
 def test_wet_surface_and_vehicle_spray_scale_with_speed(self):
  env=derive_environment("rain on wet road")
  self.assertTrue(weather_effects(env)["wet_surface"]["enabled"])
  self.assertGreater(wet_tire_spray(env,22),wet_tire_spray(env,4))
 def test_wind_motion_is_bounded_and_deterministic(self):
  a=damped_wind_displacement(1.2,0.8); self.assertEqual(a,damped_wind_displacement(1.2,0.8))
  self.assertLessEqual(abs(a),7.5)
