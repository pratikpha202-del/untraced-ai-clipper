import unittest

from untraced_2d_engine.color_design import ORGAN_COLORS, resolve_character_palette


class CharacterColorDesignTests(unittest.TestCase):
    def test_skin_tone_and_costume_follow_explicit_description(self):
        palette = resolve_character_palette(
            "medium brown skin, black hair, dark blue rain jacket, white shoes",
            "rainy railway platform at night"
        )
        self.assertEqual(palette["skin"], (177, 119, 83))
        self.assertEqual(palette["hair"], (35, 38, 45))
        self.assertEqual(palette["outfit"], (47, 91, 150))
        self.assertEqual(palette["light_profile"], "cool_night")

    def test_scene_light_changes_without_mutating_character_identity(self):
        character = resolve_character_palette("fair skin, brown hair, red shirt", "day")
        night = resolve_character_palette("fair skin, brown hair, red shirt", "midnight rain")
        self.assertEqual(character["skin"], night["skin"])
        self.assertEqual(character["outfit"], night["outfit"])
        self.assertNotEqual(character["ambient_rgb"], night["ambient_rgb"])

    def test_organ_palette_has_educational_tissue_colors_and_is_hidden_by_default(self):
        palette = resolve_character_palette("traveler", "night")
        self.assertIn("heart", ORGAN_COLORS)
        self.assertIn("liver", ORGAN_COLORS)
        self.assertEqual(palette["organs"], ORGAN_COLORS)
        self.assertEqual(palette["organ_display_policy"], "hidden_unless_explicit_anatomy_cutaway")


if __name__ == "__main__":
    unittest.main()
