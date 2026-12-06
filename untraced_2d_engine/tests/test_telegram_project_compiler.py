import unittest

from untraced_2d_engine.telegram_project_compiler import (
    TelegramProjectCompileError, compile_telegram_production_project,
)


def fixture():
    return {
        "topic": "A short horror story",
        "production": {
            "scenes": [
                {"scene": 2, "narration_beat": "The door opens.", "start_time": 3, "end_time": 6},
                {"scene": 1, "narration_beat": "The hallway is silent.", "duration": 3},
            ],
            "animation_scene_authoring": {
                "title": "The hallway",
                "fps": 24,
                "scenes": [
                    {"scene": 1, "background_layers": [{"asset": "backgrounds/hall.png", "depth": 0.2}],
                     "sprites": [{"character_id": "mira", "x": 540, "y": 900}]},
                    {"scene": 2, "background": "backgrounds/door.png", "sprites": []},
                ],
            },
        },
    }


class TelegramProjectCompilerTests(unittest.TestCase):
    def test_compiles_saved_scenes_in_order_and_preserves_narration_timing(self):
        result = compile_telegram_production_project(fixture())
        self.assertEqual([scene["id"] for scene in result["scenes"]], ["scene-001", "scene-002"])
        self.assertEqual(result["scenes"][0]["narration"], "The hallway is silent.")
        self.assertEqual(result["scenes"][0]["duration"], 3)
        self.assertEqual(result["scenes"][1]["duration"], 3)
        self.assertEqual(result["script_metadata"]["scene_count"], 2)
        self.assertTrue(result["script_metadata"]["narration_preserved"])

    def test_rejects_missing_independent_background_plate(self):
        project = fixture()
        project["production"]["animation_scene_authoring"]["scenes"][0].pop("background_layers")
        with self.assertRaisesRegex(TelegramProjectCompileError, "independently authored background"):
            compile_telegram_production_project(project)

    def test_rejects_full_scene_image_with_character_overlay(self):
        project = fixture()
        scene = project["production"]["animation_scene_authoring"]["scenes"][0]
        scene["background"] = "backgrounds/full-scene.png"
        scene["background_source"] = "full_scene_image"
        with self.assertRaisesRegex(TelegramProjectCompileError, "full-scene image"):
            compile_telegram_production_project(project)

    def test_rejects_missing_scene_authoring_or_unmatched_scene_numbers(self):
        project = fixture()
        project["production"]["animation_scene_authoring"]["scenes"].pop()
        with self.assertRaisesRegex(TelegramProjectCompileError, "exactly one"):
            compile_telegram_production_project(project)

    def test_rejects_invalid_timing_and_narration(self):
        project = fixture()
        project["production"]["scenes"][0]["end_time"] = 2
        with self.assertRaisesRegex(TelegramProjectCompileError, "duration must be positive"):
            compile_telegram_production_project(project)
        project = fixture()
        project["production"]["scenes"][0]["narration_beat"] = ""
        with self.assertRaisesRegex(TelegramProjectCompileError, "no saved narration"):
            compile_telegram_production_project(project)

    def test_rejects_invalid_background_layer_contract(self):
        project = fixture()
        project["production"]["animation_scene_authoring"]["scenes"][0]["background_layers"][0]["depth"] = 1.5
        with self.assertRaisesRegex(TelegramProjectCompileError, "depth exceeds"):
            compile_telegram_production_project(project)

    def test_rejects_sprite_without_renderable_asset_reference(self):
        project = fixture()
        project["production"]["animation_scene_authoring"]["scenes"][0]["sprites"] = [{"x": 20, "y": 30}]
        with self.assertRaisesRegex(TelegramProjectCompileError, "character_id, asset, or rig"):
            compile_telegram_production_project(project)

    def test_rejects_camera_keyframes_outside_scene_duration(self):
        project = fixture()
        scene = project["production"]["animation_scene_authoring"]["scenes"][0]
        scene["camera"] = {"keyframes": [{"time": 0, "zoom": 1}, {"time": 4, "zoom": 1.2}]}
        with self.assertRaisesRegex(TelegramProjectCompileError, "within the scene"):
            compile_telegram_production_project(project)

    def test_rejects_duplicate_authored_scene_ids(self):
        project = fixture()
        scenes = project["production"]["animation_scene_authoring"]["scenes"]
        scenes[1]["id"] = "scene-001"
        with self.assertRaisesRegex(TelegramProjectCompileError, "duplicate id"):
            compile_telegram_production_project(project)

    def test_rejects_duplicate_and_invalid_scene_numbers(self):
        project = fixture()
        project["production"]["scenes"][1]["scene"] = 2
        with self.assertRaisesRegex(TelegramProjectCompileError, "Duplicate saved"):
            compile_telegram_production_project(project)


if __name__ == "__main__":
    unittest.main()
