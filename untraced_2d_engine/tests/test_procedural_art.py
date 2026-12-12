import tempfile
import unittest
from pathlib import Path
from PIL import Image, ImageChops

from untraced_2d_engine.engine import render_project
from untraced_2d_engine.procedural_art import build_image_less_project, _background


class ImageLessProceduralArtTests(unittest.TestCase):
    def test_scene_plan_generates_local_background_and_character_without_image_provider(self):
        source = {
            "title": "Last Train",
            "fps": 2,
            "image_less_mode": True,
            "characters": {"lead": {"description": "young traveler in a jacket"}},
            "scenes": [{
                "id": "platform_night",
                "duration_seconds": 2,
                "visual_description": "A deserted railway station at night in heavy rain and fog",
                "action": "The traveler walks slowly along the platform",
                "emotion": "afraid and shocked",
                "character_ids": ["lead"],
            }],
        }
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            generated = build_image_less_project(source, root)
            scene = generated["scenes"][0]
            self.assertTrue(generated["image_less_generated"])
            self.assertEqual(generated["image_generation_provider"], "none")
            self.assertTrue((root / scene["background"]).is_file())
            self.assertEqual(len(scene["sprites"]), 1)
            sprite = scene["sprites"][0]
            self.assertEqual(sprite["character_id"], "lead")
            self.assertEqual(sprite["motion_model"], "anatomical_physiology_gait")
            self.assertIn("part_motion", sprite)
            rig = generated["characters"]["lead"]["rig"]
            self.assertGreaterEqual(len(rig), 10)
            for part in rig:
                part_file = root / part["asset"]
                self.assertTrue(part_file.is_file(), part["id"])
                with Image.open(part_file) as image:
                    self.assertEqual(image.mode, "RGBA")
            self.assertGreater(len(list(root.rglob("*.png"))), 5)

    def test_multiple_aspect_workspaces_do_not_share_generated_rig_paths(self):
        source = {
            "title": "Aspect isolation",
            "fps": 2,
            "image_less_mode": True,
            "characters": {"lead": {"description": "young traveler in a jacket"}},
            "scenes": [{
                "id": "platform_night", "duration_seconds": 2,
                "visual_description": "A deserted railway station at night",
                "action": "The traveler waits", "character_ids": ["lead"],
            }],
        }
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            first_root, second_root = root / "vertical", root / "horizontal"
            first = build_image_less_project(source, first_root)
            second = build_image_less_project(source, second_root)
            self.assertNotIn("rig", source["characters"]["lead"])
            for generated, workspace in ((first, first_root), (second, second_root)):
                for part in generated["characters"]["lead"]["rig"]:
                    self.assertTrue((workspace / part["asset"]).is_file(), part["asset"])

    def test_location_specific_backgrounds_differ_for_corridor_forest_and_cemetery(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            corridor = root / "corridor.png"
            forest = root / "forest.png"
            cemetery = root / "cemetery.png"
            classroom = root / "classroom.png"
            _background("abandoned hospital corridor at night", corridor, "same-seed")
            _background("dense forest at night with mist", forest, "same-seed")
            _background("old cemetery at night", cemetery, "same-seed")
            _background("abandoned classroom at night", classroom, "same-seed")
            with Image.open(corridor) as a, Image.open(forest) as b:
                self.assertIsNotNone(ImageChops.difference(a, b).getbbox())
            with Image.open(forest) as b, Image.open(cemetery) as c:
                self.assertIsNotNone(ImageChops.difference(b, c).getbbox())
            with Image.open(classroom) as a, Image.open(cemetery) as b:
                self.assertIsNotNone(ImageChops.difference(a, b).getbbox())
            for path in (corridor, forest, cemetery, classroom):
                with Image.open(path) as image:
                    self.assertEqual(image.size, (540, 960))

    def test_generated_scene_is_consumable_by_owned_renderer(self):
        source = {
            "title": "A quiet station",
            "fps": 2,
            "characters": {"lead": {"description": "traveler"}},
            "scenes": [{
                "id": "station",
                "duration_seconds": 2,
                "visual_description": "A railway station at night",
                "action": "The traveler waits",
                "emotion": "nervous",
                "character_ids": ["lead"],
            }],
        }
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            generated = build_image_less_project(source, root)
            project_path = root / "project.json"
            import json
            project_path.write_text(json.dumps(generated), encoding="utf-8")
            result = render_project(project_path, root / "frames", aspect="9:16", fps=2)
            self.assertEqual(result["frames"], 4)
            self.assertTrue((root / "frames" / "frame_000003.png").is_file())


    def test_walk_scene_compiles_biomechanical_keyframes_for_owned_renderer(self):
        source = {
            "title": "Walk cycle",
            "fps": 12,
            "characters": {"lead": {"description": "traveler"}},
            "scenes": [{
                "id": "walk", "duration_seconds": 2,
                "visual_description": "Railway platform at night",
                "action": "The traveler walks forward",
                "emotion": "afraid", "character_ids": ["lead"],
            }],
        }
        with tempfile.TemporaryDirectory() as temp:
            generated = build_image_less_project(source, Path(temp))
            sprite = generated["scenes"][0]["sprites"][0]
            self.assertEqual(sprite["motion_model"], "anatomical_physiology_gait")
            self.assertGreater(len(sprite["keyframes"]), 10)
            self.assertIn("left_thigh", sprite["part_motion"])
            self.assertIn("eyelids", sprite["part_motion"])
            self.assertGreater(sprite["keyframes"][-1]["x"], sprite["keyframes"][0]["x"])
            self.assertGreater(
                max(frame["rotation"] for frame in sprite["keyframes"]),
                min(frame["rotation"] for frame in sprite["keyframes"]),
            )

    def test_night_texting_scene_gets_phone_screen_light(self):
        source = {
            "title": "Adhoori Kahani",
            "fps": 2,
            "characters": {"lead": {"description": "young anime character in a night room"}},
            "scenes": [{
                "id": "night_texting", "duration_seconds": 2,
                "visual_description": "A young person texting on a phone in a rainy bedroom at night",
                "background_description": "Night room with rainy window and bedside lamp",
                "action": "The character reads a text message on the phone",
                "emotion": "thoughtful", "character_ids": ["lead"],
            }],
        }
        with tempfile.TemporaryDirectory() as temp:
            generated = build_image_less_project(source, Path(temp))
            scene = generated["scenes"][0]
            sprite = scene["sprites"][0]
            self.assertTrue(sprite.get("character_lights"))
            self.assertEqual(sprite["character_lights"][0]["color"], [115, 174, 238])
            with Image.open(Path(temp) / scene["background"]) as background:
                self.assertEqual(background.size, (540, 960))


if __name__ == "__main__":
    unittest.main()
