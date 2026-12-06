import unittest
from PIL import Image, ImageDraw

from untraced_2d_engine.engine import _apply_camera_transform


class CameraTransformTests(unittest.TestCase):
    def test_zoom_applies_to_full_composite(self):
        frame = Image.new("RGBA", (40, 40), (0, 0, 0, 255))
        ImageDraw.Draw(frame).rectangle((18, 18, 21, 21), fill=(255, 255, 255, 255))
        result = _apply_camera_transform(frame, {"zoom": 2}, 0)
        white = sum(
            1
            for y in range(result.height)
            for x in range(result.width)
            if result.getpixel((x, y))[:3] == (255, 255, 255)
        )
        self.assertGreater(white, 16)

    def test_camera_keyframes_interpolate_pan_and_zoom(self):
        frame = Image.new("RGBA", (40, 40), (0, 0, 0, 255))
        ImageDraw.Draw(frame).rectangle((18, 18, 19, 19), fill=(255, 0, 0, 255))
        camera = {"keyframes": [
            {"time": 0, "x": 0, "y": 0, "scale": 1},
            {"time": 2, "x": 8, "y": 0, "scale": 1},
        ]}
        result = _apply_camera_transform(frame, camera, 1)
        self.assertEqual(result.getpixel((22, 18)), (255, 0, 0, 255))

    def test_invalid_zoom_is_rejected(self):
        frame = Image.new("RGBA", (20, 20), (0, 0, 0, 255))
        with self.assertRaisesRegex(ValueError, "camera zoom"):
            _apply_camera_transform(frame, {"zoom": 4}, 0)


if __name__ == "__main__":
    unittest.main()
