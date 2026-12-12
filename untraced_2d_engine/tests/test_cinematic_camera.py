"""Regression tests for cinematic camera timelines and final-frame transforms."""
import unittest

from PIL import Image

from untraced_2d_engine.engine import EngineError, _apply_camera, _camera_state, _normalize_camera


class CinematicCameraTests(unittest.TestCase):
    def test_camera_keyframes_use_smoothstep_for_pan_and_zoom(self):
        camera = {
            "keyframes": [
                {"time": 0, "x": -20, "y": 10, "zoom": 1.0},
                {"time": 4, "x": 20, "y": -10, "zoom": 2.0},
            ]
        }
        quarter = _camera_state(camera, 1)
        midpoint = _camera_state(camera, 2)
        self.assertAlmostEqual(quarter["x"], -13.75)
        self.assertAlmostEqual(quarter["y"], 6.875)
        self.assertAlmostEqual(quarter["zoom"], 1.15625)
        self.assertAlmostEqual(midpoint["x"], 0)
        self.assertAlmostEqual(midpoint["y"], 0)
        self.assertAlmostEqual(midpoint["zoom"], 1.5)

    def test_camera_holds_first_and_last_keyframe_outside_timeline(self):
        camera = {
            "x": 3,
            "keyframes": [
                {"time": 1, "x": 10, "zoom": 1.2},
                {"time": 3, "x": 30, "zoom": 1.8},
            ],
        }
        self.assertEqual(_camera_state(camera, 0), {"x": 10.0, "y": 0.0, "zoom": 1.2})
        self.assertEqual(_camera_state(camera, 5), {"x": 30.0, "y": 0.0, "zoom": 1.8})

    def test_legacy_scale_keyframes_are_normalized_for_camera_and_parallax(self):
        camera = {
            "keyframes": [
                {"time": 0, "x": 0, "scale": 1.0},
                {"time": 2, "x": 20, "scale": 2.0},
            ]
        }
        state = _camera_state(camera, 1)
        self.assertAlmostEqual(state["zoom"], 1.5)
        self.assertAlmostEqual(state["x"], 10.0)


    def test_descriptive_camera_direction_is_safe_and_keeps_neutral_transform(self):
        camera = _normalize_camera("Slow push-in toward the teacher")
        self.assertEqual(camera["description"], "Slow push-in toward the teacher")
        self.assertEqual(_camera_state(camera, 2), {"x": 0.0, "y": 0.0, "zoom": 1.0})

    def test_camera_transform_preserves_output_dimensions_and_changes_pixels(self):
        frame = Image.new("RGBA", (64, 64), (0, 0, 0, 255))
        for x in range(64):
            for y in range(64):
                frame.putpixel((x, y), (x * 4, y * 4, 90, 255))
        moved = _apply_camera(frame, {"x": 8, "y": -5, "zoom": 1.25}, 0)
        self.assertEqual(moved.size, frame.size)
        self.assertNotEqual(list(moved.getdata()), list(frame.getdata()))

    def test_camera_rejects_non_finite_and_out_of_range_zoom(self):
        with self.assertRaises(EngineError):
            _camera_state({"zoom": 4.1}, 0)
        with self.assertRaises(EngineError):
            _camera_state({"zoom": float("nan")}, 0)
        with self.assertRaises(EngineError):
            _camera_state(
                {"keyframes": [{"time": 0, "zoom": 0.4}, {"time": 1, "zoom": 0.4}]},
                0.5,
            )


if __name__ == "__main__":
    unittest.main()
