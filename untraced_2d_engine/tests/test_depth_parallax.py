"""Unit tests for depth-aware parallax offsets."""
import unittest

from untraced_2d_engine.engine import EngineError, _parallax_layer_offset


class DepthParallaxTests(unittest.TestCase):
    def test_far_plane_does_not_move_with_camera_pan(self):
        self.assertEqual(
            _parallax_layer_offset({"x": 120, "y": -40}, 0.0),
            (-120.0, 40.0),
        )

    def test_near_plane_uses_full_camera_pan(self):
        self.assertEqual(
            _parallax_layer_offset({"x": 120, "y": -40}, 1.0),
            (0.0, 0.0),
        )

    def test_midground_moves_proportionally(self):
        self.assertEqual(
            _parallax_layer_offset({"x": 100, "y": 50}, 0.25),
            (-75.0, -37.5),
        )

    def test_depth_outside_normalized_range_is_rejected(self):
        for depth in (-0.01, 1.01):
            with self.subTest(depth=depth):
                with self.assertRaises(EngineError):
                    _parallax_layer_offset({"x": 0, "y": 0}, depth)

    def test_zoom_compensation_preserves_depth_weighted_pan(self):
        camera = {"x": 80, "y": -40, "zoom": 2.0}
        offset_x, offset_y = _parallax_layer_offset(camera, 0.25)
        self.assertAlmostEqual(camera["x"] + camera["zoom"] * offset_x, 20.0)
        self.assertAlmostEqual(camera["y"] + camera["zoom"] * offset_y, -10.0)

    def test_zoom_out_compensation_preserves_depth_weighted_pan(self):
        camera = {"x": -30, "y": 20, "zoom": 0.5}
        offset_x, offset_y = _parallax_layer_offset(camera, 0.5)
        self.assertAlmostEqual(camera["x"] + camera["zoom"] * offset_x, -15.0)
        self.assertAlmostEqual(camera["y"] + camera["zoom"] * offset_y, 10.0)

    def test_invalid_camera_zoom_is_rejected(self):
        for zoom in (0.49, 4.01, float("nan")):
            with self.subTest(zoom=zoom):
                with self.assertRaises(EngineError):
                    _parallax_layer_offset({"x": 0, "y": 0, "zoom": zoom}, 0.5)


if __name__ == "__main__":
    unittest.main()
