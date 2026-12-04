"""Unit tests for depth-aware parallax offsets and rendered camera behavior."""
import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from untraced_2d_engine.engine import EngineError, _parallax_layer_offset, render_project


class DepthParallaxTests(unittest.TestCase):
    def test_far_plane_does_not_move_with_camera_pan(self):
        self.assertEqual(
            _parallax_layer_offset({"x": 120, "y": -40}, 0.0),
            (120.0, -40.0),
        )

    def test_near_plane_uses_full_camera_pan(self):
        self.assertEqual(
            _parallax_layer_offset({"x": 120, "y": -40}, 1.0),
            (0.0, 0.0),
        )

    def test_midground_moves_proportionally(self):
        self.assertEqual(
            _parallax_layer_offset({"x": 100, "y": 50}, 0.25),
            (75.0, 37.5),
        )

    def test_depth_outside_normalized_range_is_rejected(self):
        for depth in (-0.01, 1.01):
            with self.subTest(depth=depth):
                with self.assertRaises(EngineError):
                    _parallax_layer_offset({"x": 0, "y": 0}, depth)

    def test_zoom_compensation_preserves_depth_weighted_pan(self):
        camera = {"x": 80, "y": -40, "zoom": 2.0}
        offset_x, offset_y = _parallax_layer_offset(camera, 0.25)
        self.assertAlmostEqual(camera["zoom"] * offset_x - camera["x"] * camera["zoom"], -20.0)
        self.assertAlmostEqual(camera["zoom"] * offset_y - camera["y"] * camera["zoom"], 10.0)

    def test_zoom_out_compensation_preserves_depth_weighted_pan(self):
        camera = {"x": -30, "y": 20, "zoom": 0.5}
        offset_x, offset_y = _parallax_layer_offset(camera, 0.5)
        self.assertAlmostEqual(camera["zoom"] * offset_x - camera["x"] * camera["zoom"], 15.0)
        self.assertAlmostEqual(camera["zoom"] * offset_y - camera["y"] * camera["zoom"], -10.0)

    def test_render_project_updates_parallax_for_animated_camera_pan(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            plate = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
            draw = ImageDraw.Draw(plate)
            draw.rectangle((520, 920, 559, 959), fill=(255, 0, 0, 255))
            plate.save(root / "plate.png")

            project = {
                "fps": 1,
                "aspect_ratio": "9:16",
                "scenes": [{
                    "duration": 2,
                    "background_layers": [{"asset": "plate.png", "depth": 0.5}],
                    "camera": {
                        "keyframes": [
                            {"time": 0, "x": 0, "y": 0, "zoom": 2},
                            {"time": 1, "x": 10, "y": 0, "zoom": 2},
                        ]
                    },
                }],
            }
            project_path = root / "project.json"
            project_path.write_text(json.dumps(project), encoding="utf-8")
            output = root / "frames"
            result = render_project(project_path, output, fps=1)
            self.assertEqual(result["frames"], 2)

            def red_centroid_x(path):
                frame = Image.open(path).convert("RGBA")
                points = [
                    x
                    for y in range(frame.height)
                    for x in range(frame.width)
                    if (lambda pixel: pixel[0] > 200 and pixel[1] < 40 and pixel[2] < 40 and pixel[3] > 0)(
                        frame.getpixel((x, y))
                    )
                ]
                self.assertTrue(points, "expected the red foreground marker in the rendered frame")
                return sum(points) / len(points)

            first = red_centroid_x(output / "frame_000000.png")
            second = red_centroid_x(output / "frame_000001.png")
            self.assertAlmostEqual(second - first, -5.0, delta=1.5)

    def test_invalid_camera_zoom_is_rejected(self):
        for zoom in (0.49, 4.01, float("nan")):
            with self.subTest(zoom=zoom):
                with self.assertRaises(EngineError):
                    _parallax_layer_offset({"x": 0, "y": 0, "zoom": zoom}, 0.5)


if __name__ == "__main__":
    unittest.main()
