import unittest

from services.procedural_scene_director import (
    SceneDirectorError, _blink_timeline, _camera_motion, compile_owned_scene_project,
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
        self.assertIn("x_ratio", result["scenes"][0]["effects"]["glow"][0])
        self.assertIn("keyframes", result["scenes"][0]["camera"])


    def test_shot_grammar_changes_character_framing_scale(self):
        source = plan()
        source["scenes"] = []
        for index, shot in enumerate(("wide", "medium", "close_up"), start=1):
            scene = dict(plan()["scenes"][0])
            scene["id"] = f"scene_{index:03d}"
            scene["shot_type"] = shot
            source["scenes"].append(scene)
        result = compile_owned_scene_project(
            source,
            scene_backgrounds={f"scene_{i:03d}": f"backgrounds/{i}.png" for i in range(1, 4)},
            character_rigs=rig(),
        )
        scales = [scene["sprites"][0]["scale"] for scene in result["scenes"]]
        self.assertEqual(scales, [0.84, 1.0, 1.12])

    def test_multiple_characters_get_distinct_positions_and_active_speaker_label(self):
        source = plan()
        source["characters"]["friend"] = dict(source["characters"]["hero"])
        source["scenes"][0]["character_ids"] = ["hero", "friend"]
        source["scenes"][0]["speaker_id"] = "friend"
        source["scenes"][0]["speaker"] = "Mira"
        source["scenes"][0]["dialogue"] = "मला काहीतरी दिसलं."
        prepared = rig()
        prepared["friend"] = prepared["hero"]
        result = compile_owned_scene_project(
            source, scene_backgrounds={"scene_001": "backgrounds/bedroom.png"},
            character_rigs=prepared,
        )
        scene = result["scenes"][0]
        sprites = {item["character_id"]: item for item in scene["sprites"]}
        self.assertNotEqual(sprites["hero"]["x"], sprites["friend"]["x"])
        self.assertTrue(sprites["friend"]["speaker_active"])
        self.assertFalse(sprites["hero"]["speaker_active"])
        self.assertEqual(scene["dialogue"], "मला काहीतरी दिसलं.")
        self.assertEqual(scene["speaker"], "Mira")
        self.assertTrue(scene["subtitle"])

    def test_complete_head_layer_can_supply_hair_and_ik_chains_are_preserved(self):
        prepared = rig()
        prepared["hero"]["rig"] = [
            part for part in prepared["hero"]["rig"] if part["id"] != "hair"
        ]
        prepared["hero"]["ik_chains"] = [{"id": "left_arm", "upper_part": "left_arm"}]
        result = compile_owned_scene_project(
            plan(), scene_backgrounds={"scene_001": "backgrounds/bedroom.png"},
            character_rigs=prepared,
        )
        self.assertEqual(result["characters"]["hero"]["ik_chains"], prepared["hero"]["ik_chains"])

    def test_marathi_scene_actions_compile_to_walk_turn_and_fear_motion(self):
        source = plan()
        source["scenes"][0]["action"] = "ती हळू चालते आणि आवाजाकडे वळून पाहते"
        source["scenes"][0]["emotion"] = "ती खूप घाबरलेली आहे"
        result = compile_owned_scene_project(
            source, scene_backgrounds={"scene_001": "backgrounds/hallway.png"},
            character_rigs=rig(),
        )
        sprite = result["scenes"][0]["sprites"][0]
        self.assertEqual(len(sprite["part_motion"]["left_leg"]["keyframes"]), 5)
        self.assertEqual(len(sprite["part_motion"]["right_leg"]["keyframes"]), 5)
        self.assertIn("head", sprite["part_motion"])
        self.assertIn("mouth", sprite["part_states"])

    def test_marathi_open_and_hold_object_actions_animate_the_arms(self):
        source = plan()
        source["scenes"][0]["action"] = "तो जुने पुस्तक उघडतो आणि हातात धरतो"
        source["scenes"][0]["visual_description"] = "तो पुस्तकातील अक्षरे वाचतो"
        result = compile_owned_scene_project(
            source, scene_backgrounds={"scene_001": "backgrounds/archive.png"},
            character_rigs=rig(),
        )
        sprite = result["scenes"][0]["sprites"][0]
        self.assertIn("left_arm", sprite["part_motion"])
        self.assertIn("right_arm", sprite["part_motion"])

    def test_camera_description_compiles_to_real_zoom_keyframes(self):
        camera = _camera_motion("slow controlled push-in, eye-level", 8)
        self.assertEqual(camera["keyframes"][0]["scale"], 1.0)
        self.assertEqual(camera["keyframes"][-1]["scale"], 1.08)
        self.assertEqual(camera["keyframes"][-1]["time"], 8)


    def test_marathi_camera_directions_compile_to_pan_and_tilt(self):
        camera = _camera_motion("उजवीकडे पॅन करा आणि वर टिल्ट करा", 6)
        self.assertEqual(camera["keyframes"][-1]["x"], 36.0)
        self.assertEqual(camera["keyframes"][-1]["y"], -24.0)

    def test_camera_description_compiles_zoom_out(self):
        camera = _camera_motion("slow zoom out", 6)
        self.assertEqual(camera["keyframes"][0]["scale"], 1.08)
        self.assertEqual(camera["keyframes"][-1]["scale"], 1.0)

    def test_camera_description_compiles_pan_direction(self):
        camera = _camera_motion("pan right and tilt up", 6)
        self.assertEqual(camera["keyframes"][-1]["x"], 36.0)
        self.assertEqual(camera["keyframes"][-1]["y"], -24.0)

    def test_blink_uses_half_lid_art_when_available(self):
        events = _blink_timeline(8, "open", "half")
        self.assertIn({"time": 1.35, "state": "half"}, events)
        self.assertIn({"time": 1.43333, "state": "closed"}, events)
        self.assertIn({"time": 1.51667, "state": "half"}, events)
        self.assertIn({"time": 1.6, "state": "open"}, events)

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


    def test_generic_camera_description_gets_subtle_deterministic_motion(self):
        first = _camera_motion("wide shot, eye-level", 6, 0)
        second = _camera_motion("wide shot, eye-level", 6, 1)
        self.assertNotEqual(first["keyframes"], second["keyframes"])
        self.assertGreater(first["keyframes"][-1]["scale"], 1.0)
        self.assertNotEqual(second["keyframes"][-1]["x"], 0.0)

    def test_explicit_static_camera_is_preserved(self):
        camera = _camera_motion("static locked tripod shot", 6, 3)
        self.assertEqual(camera["keyframes"][0]["scale"], 1.0)
        self.assertEqual(camera["keyframes"][-1]["scale"], 1.0)
        self.assertEqual(camera["keyframes"][-1]["x"], 0.0)

    def test_marathi_surprise_and_listening_cues_trigger_head_reaction(self):
        source = plan()
        source["scenes"][0]["action"] = "आवाज ऐकून तो अचानक दचकतो"
        source["scenes"][0]["emotion"] = "चकित आणि घाबरलेला"
        result = compile_owned_scene_project(
            source, scene_backgrounds={"scene_001": "backgrounds/hallway.png"},
            character_rigs=rig(),
        )
        self.assertIn("head", result["scenes"][0]["sprites"][0]["part_motion"])

if __name__ == "__main__":
    unittest.main()
