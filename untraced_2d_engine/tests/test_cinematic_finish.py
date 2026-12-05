import unittest
from PIL import Image, ImageChops

from untraced_2d_engine.cinematic_finish import finish_college_plate


class CinematicFinishTests(unittest.TestCase):
    def test_preserves_vertical_resolution_and_adds_detail(self):
        source = Image.new("RGB", (1080, 1920), (90, 110, 130))
        result = finish_college_plate(source, "college_ride")
        self.assertEqual(result.size, (1080, 1920))
        self.assertIsNotNone(ImageChops.difference(source, result).getbbox())

    def test_cafe_finish_is_deterministic(self):
        source = Image.new("RGB", (1080, 1920), (70, 80, 90))
        first = finish_college_plate(source, "cafe_talk")
        second = finish_college_plate(source, "cafe_talk")
        self.assertEqual(first.tobytes(), second.tobytes())

    def test_rejects_wrong_canvas_size(self):
        with self.assertRaisesRegex(ValueError, "1080x1920"):
            finish_college_plate(Image.new("RGB", (540, 960)), "college_ride")


if __name__ == "__main__":
    unittest.main()
