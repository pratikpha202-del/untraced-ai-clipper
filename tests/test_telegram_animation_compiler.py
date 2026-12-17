import unittest

from services.telegram_animation_compiler import (
    TelegramAnimationCompileError,
    compile_telegram_project_animation_plan,
)


def saved_project():
    return {
        "title": "Ik adhuri kahani",
        "production": {
            "character_bible": {
                "visual_style": "cinematic 2D anime",
                "characters": [{
                    "id": "char_01",
                    "name": "Aarav",
                    "face_and_hair": "messy black hair, sharp eyes",
                    "body_and_posture": "slim build",
                    "fixed_costume": "dark hoodie",
                }],
            },
            "scenes": [{
                "scene": 1,
                "image_prompt": "Aarav stands in a moonlit corridor, slowly turning toward a sound.",
                "narration_beat": "He hears a sound behind him.",
                "start_seconds": 0,
                "end_seconds": 7.2,
            }, {
                "scene": 2,
                "image_prompt": "An empty abandoned room with a swinging lamp.",
                "narration_beat": "The room is empty.",
                "duration_seconds": 4,
            }],
        },
    }


class TelegramAnimationCompilerTests(unittest.TestCase):
    def test_compiles_saved_scenes_and_locks_character_references(self):
        result = compile_telegram_project_animation_plan(
            saved_project(),
            character_reference_paths={"char_01": ["refs/aarav.png"]},
        )
        plan = result["animation_project"]
        self.assertEqual(plan["title"], "Ik adhuri kahani")
        self.assertEqual(plan["aspect_ratio"], "9:16")
        self.assertEqual(plan["characters"]["char_01"]["reference_images"], ["refs/aarav.png"])
        self.assertEqual(plan["scenes"][0]["character_ids"], ["char_01"])
        self.assertEqual(plan["scenes"][0]["duration_seconds"], 8)
        self.assertEqual(plan["scenes"][0]["narration"], "He hears a sound behind him.")
        self.assertIsInstance(plan["scenes"][0]["camera"], str)
        self.assertIn("camera", plan["scenes"][0])
        self.assertEqual(plan["scenes"][1]["character_ids"], [])
        self.assertEqual(result["source_timing"][0]["source_duration_seconds"], None)
        self.assertFalse(result["render_prerequisites"]["slideshow_fallback"])

    def test_background_only_project_compiles_without_character_references(self):
        project = saved_project()
        project["production"]["image_generation_mode"] = "background_only"
        project["production"]["character_bible"]["characters"] = []
        project["production"]["scenes"] = [{
            "scene": 1,
            "image_prompt": "A vast submerged ancient city, stone streets and monumental buildings under blue water.",
            "narration_beat": "The camera glides over the ruins as particles drift through the water.",
            "duration_seconds": 12,
            "image_role": "background_only",
        }]
        result = compile_telegram_project_animation_plan(project, character_reference_paths={})
        plan = result["animation_project"]
        self.assertEqual(plan["characters"], {})
        self.assertTrue(plan["allow_characterless"])
        self.assertEqual(plan["scenes"][0]["character_ids"], [])
        self.assertEqual(result["render_prerequisites"]["character_rigs"], "not_required_for_background_only_environment_animation")

    def test_empty_character_bible_without_background_only_mode_is_rejected(self):
        project = saved_project()
        project["production"]["character_bible"]["characters"] = []
        with self.assertRaisesRegex(TelegramAnimationCompileError, "background-only mode"):
            compile_telegram_project_animation_plan(project, character_reference_paths={})

    def test_dialogue_speaker_is_added_to_scene_cast_and_preserved(self):
        project = saved_project()
        project["production"]["scenes"][0]["dialogues"] = [{
            "speaker_id": "char_01", "speaker_name": "Aarav",
            "text": "मला इथे काहीतरी विचित्र दिसतंय.", "emotion": "afraid",
        }]
        scene = compile_telegram_project_animation_plan(
            project, character_reference_paths={"char_01": ["refs/aarav.png"]},
        )["animation_project"]["scenes"][0]
        self.assertIn("char_01", scene["character_ids"])
        self.assertEqual(scene["speaker_id"], "char_01")
        self.assertEqual(scene["speaker"], "Aarav")
        self.assertEqual(scene["dialogue"], "मला इथे काहीतरी विचित्र दिसतंय.")
        self.assertEqual(scene["dialogues"][0]["emotion"], "afraid")

    def test_location_bible_metadata_is_preserved_for_environment_locking(self):
        project = saved_project()
        project["production"]["character_bible"]["locations"] = [{
            "id": "LOC_01", "name": "Vasant College rooftop",
            "fixed_visual_details": "Concrete rooftop, iron railing, old library wall, night lighting.",
        }]
        project["production"]["scenes"] = [
            {"scene": 1, "image_prompt": "Aarav on the rooftop", "narration_beat": "Aarav waits.", "location": "LOC_01"},
            {"scene": 2, "image_prompt": "Aarav checks a notebook", "narration_beat": "Aarav opens the notebook.", "location": "LOC_01"},
        ]
        scenes = compile_telegram_project_animation_plan(
            project, character_reference_paths={"char_01": ["refs/aarav.png"]},
        )["animation_project"]["scenes"]
        self.assertEqual(scenes[0]["location_id"], "LOC_01")
        self.assertEqual(scenes[1]["location_id"], "LOC_01")
        self.assertEqual(scenes[0]["environment_lock"], scenes[1]["environment_lock"])
        self.assertIn("Vasant College rooftop", scenes[0]["background_description"])

    def test_unknown_dialogue_speaker_is_rejected(self):
        project = saved_project()
        project["production"]["scenes"][0]["dialogues"] = [{
            "speaker_id": "missing_character", "text": "Hello",
        }]
        with self.assertRaisesRegex(TelegramAnimationCompileError, "unknown Character Bible speaker_id"):
            compile_telegram_project_animation_plan(
                project, character_reference_paths={"char_01": ["refs/aarav.png"]},
            )

    def test_multilingual_action_emotion_and_theme_mapping(self):
        project = saved_project()
        project["title"] = "प्राचीन भारतातील गुरुकुल"
        project["production"]["scenes"] = [{
            "scene": 1,
            "visual_description": "आर्यमन उत्तरापथावरून चालत जातो",
            "narration_beat": "तो मागे वळून पाहतो. त्याला भीती वाटते.",
        }]
        plan = compile_telegram_project_animation_plan(
            project, character_reference_paths={"char_01": ["refs/aarav.png"]},
        )["animation_project"]
        scene = plan["scenes"][0]
        self.assertEqual(plan["world_theme"], "historical_ancient")
        self.assertEqual(scene["world_theme"], "historical_ancient")
        self.assertEqual(scene["action"], "walk")
        self.assertEqual(scene["emotion"], "fear")

    def test_marathi_object_interaction_is_compiled_as_character_action(self):
        project = saved_project()
        project["production"]["scenes"] = [{
            "scene": 1,
            "visual_description": "Aarav जुने पुस्तक उघडतो आणि त्यातील चिन्हे बारकाईने पाहतो.",
            "narration_beat": "तो पुस्तकाचे कुलूप उघडतो.",
        }]
        scene = compile_telegram_project_animation_plan(
            project, character_reference_paths={"char_01": ["refs/aarav.png"]},
        )["animation_project"]["scenes"][0]
        self.assertEqual(scene["action"], "reach")

    def test_scene_shot_grammar_rotates_wide_medium_closeup(self):
        project = saved_project()
        project["production"]["scenes"] = [
            {"scene": i, "image_prompt": "Aarav in a college courtyard", "narration_beat": "He looks around."}
            for i in range(1, 4)
        ]
        scenes = compile_telegram_project_animation_plan(
            project, character_reference_paths={"char_01": ["refs/aarav.png"]},
        )["animation_project"]["scenes"]
        self.assertEqual([scene["shot_type"] for scene in scenes], ["wide", "medium", "close_up"])
        self.assertIn("pull", scenes[0]["camera"])
        self.assertIn("pan", scenes[1]["camera"])
        self.assertIn("push", scenes[2]["camera"])

    def test_horror_and_modern_projects_get_distinct_world_themes(self):
        project = saved_project()
        project["title"] = "Room 309 Horror"
        horror = compile_telegram_project_animation_plan(
            project, character_reference_paths={"char_01": ["refs/aarav.png"]},
        )["animation_project"]
        self.assertEqual(horror["world_theme"], "dark_horror")
        project["title"] = "College Love Story"
        modern = compile_telegram_project_animation_plan(
            project, character_reference_paths={"char_01": ["refs/aarav.png"]},
        )["animation_project"]
        self.assertEqual(modern["world_theme"], "modern_urban")

    def test_requires_canonical_reference_for_every_character(self):
        with self.assertRaisesRegex(TelegramAnimationCompileError, "reference image paths"):
            compile_telegram_project_animation_plan(saved_project(), character_reference_paths={})

    def test_requires_separate_scene_prompt_checkpoints(self):
        project = saved_project()
        project["production"]["scenes"] = []
        with self.assertRaisesRegex(TelegramAnimationCompileError, "scene prompt checkpoints"):
            compile_telegram_project_animation_plan(
                project, character_reference_paths={"char_01": ["refs/aarav.png"]}
            )

    def test_does_not_claim_flattened_scene_images_are_backgrounds_or_rigs(self):
        result = compile_telegram_project_animation_plan(
            saved_project(), character_reference_paths={"char_01": ["refs/aarav.png"]}
        )
        prerequisites = result["render_prerequisites"]
        self.assertIn("separate background plates", prerequisites["scene_backgrounds"])
        self.assertIn("QC-approved transparent separated parts", prerequisites["character_rigs"])

    def test_rejects_duplicate_scene_numbers(self):
        project = saved_project()
        project["production"]["scenes"].append(dict(project["production"]["scenes"][0]))
        with self.assertRaisesRegex(Exception, "duplicate id"):
            compile_telegram_project_animation_plan(
                project, character_reference_paths={"char_01": ["refs/aarav.png"]}
            )


    def test_story_world_facts_and_recurring_objects_reach_every_scene_background(self):
        project = saved_project()
        bible = project["production"]["character_bible"]
        bible.update({
            "era": "17th century",
            "region": "Central India",
            "culture": "Maratha-era central Indian culture",
            "architecture_style": "17th-century central Indian stone temple architecture",
            "genre": "mystery",
            "locations": [{
                "id": "TEMPLE_01",
                "name": "old temple in central India",
                "fixed_visual_details": "weathered basalt pillars and stepped stone courtyard",
                "era": "17th century",
                "region": "Central India",
                "architecture_style": "central Indian stone temple with carved pillars",
            }],
        })
        project["production"]["scenes"] = [{
            "scene": 1,
            "image_prompt": "Aarav discovers a sealed black leather book inside the temple.",
            "narration_beat": "The old book had mysterious engraved symbols.",
            "location": "TEMPLE_01",
            "recurring_objects": ["same black leather-bound book with identical engraved symbols"],
        }, {
            "scene": 2,
            "image_prompt": "Aarav opens the same book near the temple pillars.",
            "narration_beat": "He finds another clue in the book.",
            "location": "TEMPLE_01",
        }]
        plan = compile_telegram_project_animation_plan(
            project, character_reference_paths={"char_01": ["refs/aarav.png"]},
        )["animation_project"]
        first, second = plan["scenes"]
        self.assertEqual(first["era"], "17th century")
        self.assertEqual(first["region"], "Central India")
        self.assertIn("central Indian stone temple", first["architecture_style"])
        self.assertIn("same black leather-bound book", first["background_description"])
        self.assertIn("17th century", second["background_description"])
        self.assertIn("Central India", second["background_description"])
        self.assertEqual(plan["genre"], "mystery")

if __name__ == "__main__":
    unittest.main()
