import unittest
from PIL import Image
from untraced_2d_engine.engine import EngineError, _apply_reference_grade, _apply_reference_profile


class ReferenceProfileTests(unittest.TestCase):
    def test_both_saved_profiles_are_registered_and_distinct(self):
        base = {"scenes": [{"duration": 1, "background_layers": [{"asset": "bg.png"}]}]}
        horror = _apply_reference_profile(base, "cinematic_horror_anime")
        romance = _apply_reference_profile(base, "romantic_anime_story")
        self.assertNotEqual(horror["_reference_grade"], romance["_reference_grade"])
        self.assertEqual(horror["reference_profile"], "cinematic_horror_anime")
        self.assertEqual(romance["reference_profile"], "romantic_anime_story")
        self.assertEqual(base["scenes"][0].get("effects"), None)

    def test_profile_defaults_do_not_overwrite_scene_authorship(self):
        scene = {"duration": 1, "camera": {"zoom": 1.2}, "effects": {"rain": {"count": 5}}}
        result = _apply_reference_profile({"scenes": [scene]}, "cinematic_horror_anime")
        self.assertEqual(result["scenes"][0]["camera"]["zoom"], 1.2)
        self.assertEqual(result["scenes"][0]["effects"]["rain"]["count"], 5)

    def test_explicit_profile_layout_is_applied_without_mutating_source(self):
        scene = {
            "duration": 1,
            "sprites": [{"id": "hero", "x": 540, "y": 1120}],
            "reference_profile_layouts": {
                "cinematic_horror_anime": {
                    "sprites": {"hero": {"x": 960, "y": 560}}
                }
            },
        }
        base = {"scenes": [scene]}
        horror = _apply_reference_profile(base, "cinematic_horror_anime")
        romance = _apply_reference_profile(base, "romantic_anime_story")
        self.assertEqual(horror["scenes"][0]["sprites"][0]["x"], 960)
        self.assertEqual(horror["scenes"][0]["sprites"][0]["y"], 560)
        self.assertEqual(romance["scenes"][0]["sprites"][0]["x"], 540)
        self.assertEqual(romance["scenes"][0]["sprites"][0]["y"], 1120)
        self.assertEqual(base["scenes"][0]["sprites"][0]["x"], 540)
        self.assertEqual(base["scenes"][0]["sprites"][0]["y"], 1120)

    def test_grade_changes_pixels_and_preserves_dimensions(self):
        source = Image.new("RGBA", (16, 16), (120, 130, 140, 255))
        grade = {"brightness": 0.9, "contrast": 1.2, "saturation": 0.8,
                 "tint": [10, 40, 55], "tint_opacity": 0.1}
        result = _apply_reference_grade(source, grade)
        self.assertEqual(result.size, source.size)
        self.assertNotEqual(result.getpixel((0, 0)), source.getpixel((0, 0)))

    def test_unknown_profile_fails_closed(self):
        with self.assertRaises(EngineError):
            _apply_reference_profile({"scenes": []}, "unknown_style")


if __name__ == "__main__":
    unittest.main()
