import unittest

from services.procedural_scene_director import (
    SceneDirectorError, compile_owned_scene_project,
)


def plan():
    return {
        "title": "Moonlit Message",
        "aspect_ratio": "9:16",
        "style_guide": "cinematic 2D anime, soft cel shading",
        "characters": {
            "hero": {
                "description": "young man with dark hair and navy hoodie",
                "reference_images": ["hero-front.png"],
            }
        },
        "scenes": [{
            "id": "scene_001",
            "duration_seconds": 8,
            "narration": "He reads the message and freezes.",
            "visual_description": "medium close-up in a moonlit bedroom, phone glow on his face",
            "action": "his thumb stops scrolling, shoulders tense, eyes shift to the phone screen",
            "emotion": "quiet concern turning into shock",
            "camera": "slow push-in, eye-level",
            "character_ids": ["hero"],
        }],
    }


def rig():
    return {
        "hero": {
            "placement": {"x": 540, "y": 1100, "scale": 1.0},
            "rig": [
                {"id": "head", "asset": "hero/head.png", "pivot": [120, 100]},
                {"id": "torso", "asset": "hero/torso.png"},
                {"id": "left_arm", "asset": "hero/left_arm.png", "pivot": [35, 40]},
                {"id": "right_arm", "asset": "hero/right_arm.png", "pivot": [35, 40]},
                {"id": "left_leg", "asset": "hero/left_leg.png", "pivot": [45, 30]},
                {"id": "right_leg", "asset": "hero/right_leg.png", "pivot": [45, 30]},
                {"id": "hair", "asset": "hero/hair.png", "pivot": [120, 110]},
                {"id": "eyes", "asset": "hero/eyes_open.png",
                 "states": {"open": "hero/eyes_open.png", "closed": "hero/eyes_closed.png"}},
                {"id": "mouth", "asset": "hero/mouth_closed.png",
                 "states": {"open": "hero/mouth_open.png", "closed": "hero/mouth_closed.png"}},
            ],
        }
    }


class ProceduralSceneDirectorTests(unittest.TestCase):
    def test_compiles_scene_to_engine_project_with_character_motion(self):
        result = compile_owned_scene_project(
            plan(), scene_backgrounds={"scene_001": "backgrounds/bedroom.png"},
            character_rigs=rig(),
        )
        self.assertEqual(result["fps"], 24)
        self.assertEqual(result["scenes"][0]["background"], "backgrounds/bedroom.png")
        sprite = result["scenes"][0]["sprites"][0]
        self.assertEqual(sprite["character_id"], "hero")
        self.assertIn("head", sprite["part_motion"])
        self.assertIn("torso", sprite["part_motion"])
        self.assertIn("right_arm", sprite["part_motion"])
        self.assertIn("eyes", sprite["part_states"])
        self.assertIn("glow", result["scenes"][0]["effects"])

    def test_refuses_flattened_character_image_as_a_rig(self):
        with self.assertRaisesRegex(SceneDirectorError, "separated transparent rig"):
            compile_owned_scene_project(
                plan(), scene_backgrounds={"scene_001": "background.png"},
                character_rigs={"hero": {"image": "hero.png"}},
            )

    def test_rejects_incomplete_character_rig(self):
        incomplete = rig()
        incomplete["hero"]["rig"] = [
            part for part in incomplete["hero"]["rig"] if part["id"] != "left_leg"
        ]
        with self.assertRaisesRegex(SceneDirectorError, "missing: left leg"):
            compile_owned_scene_project(
                plan(), scene_backgrounds={"scene_001": "background.png"},
                character_rigs=incomplete,
            )

    def test_requires_background_for_every_scene(self):
        with self.assertRaisesRegex(SceneDirectorError, "prepared background"):
            compile_owned_scene_project(plan(), scene_backgrounds={}, character_rigs=rig())

    def test_rejects_invalid_fps(self):
        with self.assertRaisesRegex(SceneDirectorError, "fps"):
            compile_owned_scene_project(
                plan(), scene_backgrounds={"scene_001": "background.png"},
                character_rigs=rig(), fps=0,
            )


if __name__ == "__main__":
    unittest.main()
