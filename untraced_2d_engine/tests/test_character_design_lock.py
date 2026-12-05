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

    def test_identity_anchors_cover_face_hair_skin_and_proportions(self):
        for character_id in ("pratu", "rutuja"):
            design = get_character_design(character_id)
            anchors = design["identity_anchors"]
            for key in ("face_shape", "eyes", "eyebrows", "nose_and_mouth",
                        "skin_tone", "hair_silhouette", "build_and_proportions"):
                self.assertTrue(anchors[key], f"{character_id} is missing {key}")
            self.assertTrue(design["negative_constraints"])

    def test_master_design_is_not_mutated_by_scene_consumers(self):
        design = get_character_design("pratu")
        design["palette"]["outfit"][0] = 0
        design["identity_anchors"]["eyes"] = "changed"
        self.assertEqual(CHARACTER_DESIGNS["pratu"]["palette"]["outfit"], [42, 76, 52])
        self.assertNotEqual(CHARACTER_DESIGNS["pratu"]["identity_anchors"]["eyes"], "changed")

    def test_arya_and_shanaya_are_separate_reusable_locked_characters(self):
        arya = get_character_design("arya")
        shanaya = get_character_design("shanaya")
        self.assertTrue(arya["identity_lock"])
        self.assertTrue(shanaya["identity_lock"])
        self.assertIn("black stud", arya["identity_anchors"]["distinctive_features"])
        self.assertIn("long dark brown wavy hair", shanaya["identity_anchors"]["hair_silhouette"])
        self.assertIn("college_bike_arrival", arya["scene_outfits"])
        self.assertIn("late_night_split_screen_chat", arya["scene_outfits"])
        self.assertIn("college_bike_arrival", shanaya["scene_outfits"])
        self.assertIn("late_night_split_screen_chat", shanaya["scene_outfits"])
        self.assertIn("Arya name badge", " ".join(arya["scene_outfits"]["college_bike_arrival"]["accessories"]))
        self.assertIn("Shanaya name badge", " ".join(shanaya["scene_outfits"]["college_bike_arrival"]["accessories"]))
        self.assertIn("hoodie", arya["scene_outfits"]["late_night_split_screen_chat"]["top"])
        self.assertIn("lavender", shanaya["scene_outfits"]["late_night_split_screen_chat"]["top"])

    def test_unknown_character_fails_clearly(self):
        with self.assertRaises(ValueError):
            get_character_design("unknown")

    def test_shared_style_profile_is_cinematic_anime_and_has_identity_policy(self):
        metadata = character_visual_metadata()
        self.assertEqual(metadata["art_style"]["name"], ART_STYLE["name"])
        self.assertEqual(metadata["art_style"]["name"], "modern_2d_anime_webtoon")
        self.assertIn("face shape", metadata["art_style"]["consistency"])
        self.assertTrue(metadata["identity_policy"]["preserve_identity_across_scenes"])
        self.assertIn("pose", metadata["identity_policy"]["scene_changes_allowed"])
        self.assertIn("face_shape", metadata["identity_policy"]["identity_changes_forbidden"])


if __name__ == "__main__":
    unittest.main()
