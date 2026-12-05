import unittest

from untraced_2d_engine.character_design_lock import (
    ART_STYLE, CHARACTER_DESIGNS, get_character_design, character_visual_metadata,
)


class CharacterDesignLockTests(unittest.TestCase):
    def test_two_characters_have_stable_identity_and_complete_costumes(self):
        pratu = get_character_design("pratu")
        rutuja = get_character_design("rutuja")
        self.assertTrue(pratu["identity_lock"])
        self.assertTrue(rutuja["identity_lock"])
        self.assertIn("forest-green", pratu["description"])
        self.assertIn("off-white", pratu["description"])
        self.assertIn("dusty mauve", rutuja["description"])
        self.assertIn("cream-beige", rutuja["description"])
        self.assertEqual(pratu["palette"]["outfit"], [42, 76, 52])
        self.assertEqual(rutuja["palette"]["outfit"], [177, 112, 126])

    def test_master_design_is_not_mutated_by_scene_consumers(self):
        design = get_character_design("pratu")
        design["palette"]["outfit"][0] = 0
        self.assertEqual(CHARACTER_DESIGNS["pratu"]["palette"]["outfit"], [42, 76, 52])

    def test_unknown_character_fails_clearly(self):
        with self.assertRaises(ValueError):
            get_character_design("unknown")

    def test_shared_style_profile_is_cinematic_anime(self):
        metadata = character_visual_metadata()
        self.assertEqual(metadata["art_style"], ART_STYLE)
        self.assertEqual(metadata["art_style"]["name"], "modern_2d_anime_webtoon")
        self.assertIn("face shape", metadata["art_style"]["consistency"])


if __name__ == "__main__":
    unittest.main()
