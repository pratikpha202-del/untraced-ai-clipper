import unittest

from services.animation_pipeline import (
    AnimationPlanError, compile_animation_prompts, validate_animation_project,
)


def sample_project():
    return {
        "title": "Moonlit Message",
        "aspect_ratio": "9:16",
        "style_guide": "cinematic 2D anime, soft cel shading, fine linework",
        "characters": {
            "hero": {
                "description": "young man, tousled dark hair, navy hoodie, warm brown eyes",
                "reference_images": ["characters/hero-front.png", "characters/hero-side.png"],
                "continuity_notes": "same face, hairstyle, hoodie and proportions in every shot",
            }
        },
        "scenes": [{
            "id": "scene_001", "duration_seconds": 8,
            "narration": "He reads the message and freezes.",
            "visual_description": "medium close-up in a moonlit bedroom, phone glow on his face",
            "action": "his thumb stops scrolling, shoulders tense, eyes shift to the screen",
            "emotion": "quiet concern turning into shock, restrained and believable",
            "camera": "slow controlled push-in, eye-level framing",
            "character_ids": ["hero"],
        }],
    }


class AnimationPipelineTests(unittest.TestCase):
    def test_valid_project_compiles_reference_locked_prompt(self):
        result = compile_animation_prompts(sample_project())
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["reference_images"], [
            "characters/hero-front.png", "characters/hero-side.png"
        ])
        self.assertEqual(result[0]["character_references"]["hero"], [
            "characters/hero-front.png", "characters/hero-side.png"
        ])
        self.assertIn("CHARACTER IDENTITY LOCK — hero", result[0]["prompt"])
        self.assertIn("thumb stops scrolling", result[0]["prompt"])

    def test_multi_character_references_are_not_mixed(self):
        project = sample_project()
        project["characters"]["friend"] = {
            "description": "young woman, long black hair, lavender kurti",
            "reference_images": ["characters/friend-front.png"],
        }
        project["scenes"][0]["character_ids"] = ["hero", "friend"]
        result = compile_animation_prompts(project)[0]
        self.assertEqual(result["reference_images"], [])
        self.assertEqual(set(result["character_references"]), {"hero", "friend"})
        self.assertEqual(
            result["character_references"]["friend"],
            ["characters/friend-front.png"],
        )

    def test_explicit_environment_only_project_accepts_empty_character_map(self):
        project = sample_project()
        project["characters"] = {}
        project["allow_characterless"] = True
        project["scenes"][0]["character_ids"] = []
        project["scenes"][0]["dialogues"] = []
        checked = validate_animation_project(project)
        self.assertEqual(checked["characters"], {})
        self.assertTrue(checked["allow_characterless"])
        prompt = compile_animation_prompts(project)[0]["prompt"]
        self.assertIn("Environment and subject motion", prompt)
        self.assertIn("Do not invent people", prompt)
        self.assertNotIn("CHARACTER IDENTITY LOCK", prompt)

    def test_empty_character_map_is_rejected_without_explicit_environment_mode(self):
        project = sample_project()
        project["characters"] = {}
        with self.assertRaisesRegex(AnimationPlanError, "empty object is allowed only"):
            validate_animation_project(project)

    def test_unknown_character_is_rejected(self):
        project = sample_project()
        project["scenes"][0]["character_ids"] = ["missing"]
        with self.assertRaisesRegex(AnimationPlanError, "unknown characters"):
            validate_animation_project(project)

    def test_missing_motion_description_is_rejected(self):
        project = sample_project()
        project["scenes"][0]["action"] = ""
        with self.assertRaisesRegex(AnimationPlanError, "action"):
            validate_animation_project(project)

    def test_duration_is_limited_to_provider_supported_clip_lengths(self):
        project = sample_project()
        project["scenes"][0]["duration_seconds"] = 5
        with self.assertRaisesRegex(AnimationPlanError, "4, 6, or 8"):
            validate_animation_project(project)


    def test_owned_renderer_preserves_exact_long_scene_timing(self):
        project = sample_project()
        project["duration_policy"] = "owned_renderer"
        project["scenes"][0]["duration_seconds"] = 12.375
        checked = validate_animation_project(project)
        self.assertEqual(checked["scenes"][0]["duration_seconds"], 12.375)
        self.assertEqual(checked["duration_policy"], "owned_renderer")

    def test_owned_renderer_rejects_nonfinite_or_unbounded_scene_timing(self):
        project = sample_project()
        project["duration_policy"] = "owned_renderer"
        project["scenes"][0]["duration_seconds"] = 181
        with self.assertRaisesRegex(AnimationPlanError, "finite and between 0.1 and 180"):
            validate_animation_project(project)

    def test_scene_transition_choice_and_duration_are_preserved(self):
        project = sample_project()
        project["scenes"][0]["transition_in"] = "cut"
        project["scenes"][0]["transition_duration_seconds"] = 0.4
        checked = validate_animation_project(project)
        self.assertEqual(checked["scenes"][0]["transition_in"], "cut")
        self.assertEqual(checked["scenes"][0]["transition_duration_seconds"], 0.4)

    def test_invalid_scene_transition_is_rejected(self):
        project = sample_project()
        project["scenes"][0]["transition_in"] = "wipe"
        with self.assertRaisesRegex(AnimationPlanError, "transition_in"):
            validate_animation_project(project)

    def test_scene_transition_duration_is_bounded(self):
        project = sample_project()
        project["scenes"][0]["transition_duration_seconds"] = 3
        with self.assertRaisesRegex(AnimationPlanError, "between 0 and 2"):
            validate_animation_project(project)

    def test_duplicate_scene_ids_are_rejected(self):
        project = sample_project()
        project["scenes"].append(dict(project["scenes"][0]))
        with self.assertRaisesRegex(AnimationPlanError, "duplicate id"):
            validate_animation_project(project)


    def test_prompt_locks_region_era_architecture_and_recurring_objects(self):
        project = sample_project()
        project["genre"] = "history"
        project["era"] = "17th century"
        project["region"] = "Central India"
        project["culture"] = "Maratha-era central Indian context"
        project["architecture_style"] = "17th-century central Indian stone temple architecture"
        project["scenes"][0]["location_name"] = "an old temple in central India"
        project["scenes"][0]["background_description"] = "weathered basalt pillars and a stone courtyard"
        project["scenes"][0]["recurring_objects"] = ["same black leather-bound book with engraved symbols"]
        prompt = compile_animation_prompts(project)[0]["prompt"]
        self.assertIn("17th century", prompt)
        self.assertIn("Central India", prompt)
        self.assertIn("17th-century central Indian stone temple architecture", prompt)
        self.assertIn("same black leather-bound book", prompt)
        self.assertIn("Never substitute Japanese, Chinese, Egyptian", prompt)

    def test_unknown_genre_uses_neutral_visual_profile_without_inventing_geography(self):
        project = sample_project()
        project["genre"] = "unlisted experimental genre"
        prompt = compile_animation_prompts(project)[0]["prompt"]
        self.assertIn("Genre-specific visual treatment (general)", prompt)
        self.assertNotIn("Indian architecture", prompt)
        self.assertNotIn("Japanese architecture", prompt)

if __name__ == "__main__":
    unittest.main()
