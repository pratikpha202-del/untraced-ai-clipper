"""Regression tests for historical scene guardrails and aspect-aware character placement."""
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageChops

from untraced_2d_engine.engine import _apply_ground_shadow
from untraced_2d_engine.procedural_art import (
    _background,
    _detect_world_theme,
    _is_ancient_india_scene,
    build_image_less_project,
)


class EraAndFramingTests(unittest.TestCase):
    def test_ancient_india_detection_covers_takshashila_and_gurukul(self):
        self.assertTrue(_is_ancient_india_scene("Ancient Gurukul near Takshashila, 500 BCE"))
        self.assertTrue(_is_ancient_india_scene("प्राचीन भारतातील गुरुकुल"))
        self.assertFalse(_is_ancient_india_scene("Modern railway station at night"))

    def test_universal_world_theme_detection_keeps_genres_separate(self):
        self.assertEqual(_detect_world_theme("प्राचीन भारतातील तक्षशिला गुरुकुल"), "historical_ancient")
        self.assertEqual(_detect_world_theme("Room 309 haunted house horror"), "dark_horror")
        self.assertEqual(_detect_world_theme("College campus cafe romance"), "modern_urban")

    def test_central_india_historical_temple_is_not_misclassified_as_modern(self):
        description = "17th century central India, Madhya Pradesh, Indian stone temple"
        self.assertTrue(_is_ancient_india_scene(description))
        self.assertEqual(_detect_world_theme(description), "historical_ancient")

    def test_mystery_genre_is_not_automatically_forced_into_horror(self):
        self.assertEqual(_detect_world_theme("Unsolved mystery of an ancient manuscript"), "modern_urban")
        self.assertEqual(_detect_world_theme("रहस्यमय प्राचीन हस्तलिखित पुस्तक"), "modern_urban")

    def test_image_less_scene_receives_two_parallax_depth_overlays(self):
        source = {
            "title": "Room 309 Horror",
            "aspect_ratio": "9:16",
            "fps": 2,
            "characters": {"lead": {"description": "young adult in casual clothes"}},
            "scenes": [{
                "id": "horror_001",
                "duration_seconds": 2,
                "visual_description": "A deserted room with a flickering lamp",
                "action": "The character slowly turns",
                "character_ids": ["lead"],
            }],
        }
        with tempfile.TemporaryDirectory() as directory:
            generated = build_image_less_project(source, Path(directory))
            scene = generated["scenes"][0]
            self.assertEqual(scene["world_theme"], "dark_horror")
            self.assertEqual(len(scene["background_layers"]), 2)
            for layer in scene["background_layers"]:
                self.assertTrue((Path(directory) / layer["asset"]).is_file())
                self.assertGreater(layer["depth"], 0)
            self.assertLess(scene["background_layers"][0]["depth"], scene["background_layers"][1]["depth"])

    def test_ancient_background_uses_period_specific_art_not_city_default(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            ancient = root / "takshashila.png"
            modern = root / "modern.png"
            _background("Ancient Takshashila university stone gate, 500 BCE", ancient, "same-seed")
            _background("Modern city skyline at night", modern, "same-seed")
            with Image.open(ancient) as image:
                self.assertEqual(image.size, (540, 960))
            with Image.open(ancient) as a, Image.open(modern) as b:
                self.assertIsNotNone(ImageChops.difference(a.convert("RGB"), b.convert("RGB")).getbbox())

    def test_vertical_character_is_centered_and_ground_anchor_uses_full_render_canvas(self):
        source = {
            "title": "Ancient Gurukul",
            "aspect_ratio": "9:16",
            "fps": 2,
            "characters": {"lead": {"description": "ancient Indian student"}},
            "scenes": [{
                "id": "gurukul",
                "duration_seconds": 2,
                "visual_description": "Ancient Gurukul forest clearing near Takshashila",
                "action": "The student stands and observes the ashram",
                "character_ids": ["lead"],
            }],
        }
        with tempfile.TemporaryDirectory() as directory:
            generated = build_image_less_project(source, Path(directory))
            sprite = generated["scenes"][0]["sprites"][0]
            rig = generated["characters"]["lead"]["rig"]
            torso = next(part for part in rig if part["id"] == "torso")
            mouth = next(part for part in rig if part["id"] == "mouth")
            self.assertEqual(set(mouth["states"]), {"closed", "half", "open"})
            with Image.open(Path(directory) / torso["asset"]) as image:
                self.assertIn((207, 190, 151, 255), image.convert("RGBA").getdata())
            self.assertEqual(sprite["x"], 540)
            self.assertIn("ground_shadow", sprite)
            self.assertAlmostEqual(sprite["y"], 1920 * 0.82)
            self.assertEqual(generated["scenes"][0]["transition_in"], "crossfade")
            self.assertGreater(generated["scenes"][0]["camera"]["keyframes"][-1]["zoom"], 1.0)
            self.assertEqual(generated["transition"]["type"], "crossfade")

    def test_ground_shadow_is_drawn_beneath_character_anchor(self):
        canvas = Image.new("RGBA", (200, 200), (0, 0, 0, 0))
        result = _apply_ground_shadow(
            canvas,
            {"ground_shadow": {"offset_y": 30, "width": 80, "height": 20, "opacity": 0.5, "blur": 0}},
            {"x": 100, "y": 100},
        )
        self.assertGreater(result.getpixel((100, 130))[3], 0)
        self.assertEqual(result.getpixel((0, 0))[3], 0)

    def test_horizontal_character_is_centered_on_horizontal_canvas(self):
        source = {
            "title": "Takshashila",
            "aspect_ratio": "16:9",
            "fps": 2,
            "characters": {"lead": {"description": "ancient Indian student"}},
            "scenes": [{
                "id": "university",
                "duration_seconds": 2,
                "visual_description": "Takshashila university stone gate",
                "action": "The student walks toward the gate",
                "character_ids": ["lead"],
            }],
        }
        with tempfile.TemporaryDirectory() as directory:
            generated = build_image_less_project(source, Path(directory))
            sprite = generated["scenes"][0]["sprites"][0]
            self.assertEqual(sprite["x"], 960)
            self.assertAlmostEqual(sprite["y"], 1080 * 0.82)


if __name__ == "__main__":
    unittest.main()
