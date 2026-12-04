"""Regression coverage for stable head transforms, secondary motion and blink timing."""
import unittest

from PIL import Image, ImageDraw

from untraced_2d_engine.engine import (
    _active_part_asset, _active_part_transition, _apply_character_light_sources, _apply_character_rim_lighting, _apply_scene_light_sources, _resolve_rig_transforms, _apply_spring_lag,
)
from services.procedural_scene_director import _blink_timeline


class CharacterQualityControlTests(unittest.TestCase):
    def setUp(self):
        self.root_state = {
            "x": 100.0, "y": 200.0, "scale": 2.0,
            "rotation": 0.0, "opacity": 1.0,
        }

    def test_rigid_head_clamps_jitter_and_does_not_inherit_torso_breathing_scale(self):
        rig = [
            {"id": "torso", "x": 0, "y": 0, "idle_motion": {
                "frequency_hz": 0.25, "scale_amplitude": 0.02,
            }},
            {"id": "head", "parent": "torso", "x": 0, "y": -20, "scale": 1,
             "constraints": {
                 "rigid_head": True,
                 "max_translation_px": 3,
                 "max_rotation_degrees": 6,
             }},
        ]
        motions = {
            "head": {"keyframes": [
                {"time": 0, "x": 0, "y": -20, "rotation": 0},
                {"time": 1, "x": 30, "y": -40, "rotation": 30},
            ]}
        }
        result = _resolve_rig_transforms(rig, motions, 0.5, self.root_state)
        head = result["head"]
        self.assertAlmostEqual(head["x"], 103.0, places=2)
        self.assertAlmostEqual(head["y"], 156.43, places=2)
        self.assertAlmostEqual(head["rotation"], 6.0)
        self.assertAlmostEqual(head["scale"], 2.0)
        self.assertAlmostEqual(result["torso"]["scale"], 2.0 * (1 + 0.02 * 0.70710678), places=5)

    def test_hair_idle_motion_is_deterministic_and_bounded(self):
        rig = [
            {"id": "torso", "x": 0, "y": 0},
            {"id": "head", "parent": "torso", "x": 0, "y": -20,
             "constraints": {"rigid_head": True}},
            {"id": "hair", "parent": "head", "x": 0, "y": -5,
             "idle_motion": {"frequency_hz": 0.5, "rotation_amplitude": 1.5}},
        ]
        first = _resolve_rig_transforms(rig, {}, 0.5, self.root_state)
        second = _resolve_rig_transforms(rig, {}, 0.5, self.root_state)
        self.assertEqual(first, second)
        self.assertAlmostEqual(first["hair"]["rotation"], 1.5)

    def test_spring_lag_is_deterministic_bounded_and_follows_keyframe_motion(self):
        part = {
            "x": 0, "y": 0, "rotation": 0,
            "keyframes": [
                {"time": 0, "x": 0, "rotation": 0},
                {"time": 1, "x": 10, "rotation": 8},
            ],
            "spring_lag": {
                "delay_seconds": 0.1,
                "max_translation_px": 3,
                "max_rotation_degrees": 2,
            },
        }
        current = {"x": 10.0, "y": 0.0, "scale": 1.0, "rotation": 8.0, "opacity": 1.0}
        first = _apply_spring_lag(current, part, 1.0)
        second = _apply_spring_lag(current, part, 1.0)
        self.assertEqual(first, second)
        self.assertLess(first["x"], current["x"])
        self.assertLess(first["rotation"], current["rotation"])
        self.assertGreaterEqual(current["x"] - first["x"], 0)
        self.assertLessEqual(current["x"] - first["x"], 3)
        self.assertLessEqual(current["rotation"] - first["rotation"], 2)

    def test_idle_motion_rejects_excessive_amplitude(self):
        rig = [{"id": "torso", "x": 0, "y": 0,
                "idle_motion": {"scale_amplitude": 0.2}}]
        with self.assertRaisesRegex(ValueError, "cannot exceed"):
            _resolve_rig_transforms(rig, {}, 0.5, self.root_state)

    def test_blink_has_two_frame_half_lid_cushions_at_24_fps(self):
        events = _blink_timeline(8.0, "open", "half", fps=24)
        first_blink = events[1:5]
        self.assertEqual([item["state"] for item in first_blink],
                         ["half", "closed", "half", "open"])
        minimum = 2 / 24
        for left, right in zip(first_blink, first_blink[1:]):
            self.assertGreaterEqual(right["time"] - left["time"], minimum - 1e-5)

    def test_physiology_blink_states_resolve_to_authored_half_lid_assets(self):
        part = {
            "asset": "open.png",
            "states": {"open": "open.png", "half": "half.png", "closed": "closed.png"},
        }
        sprite = {"part_motion": {"eyelids": {"states": [
            {"time": 0.0, "state": "open"},
            {"time": 1.0, "state": "half"},
            {"time": 1.1, "state": "closed"},
        ]}}}
        self.assertEqual(_active_part_asset(part, sprite, "eyelids", 1.05), "half.png")
        self.assertEqual(_active_part_asset(part, sprite, "eyelids", 1.15), "closed.png")

    def test_eye_and_mouth_states_crossfade_across_authored_boundaries(self):
        part = {"asset": "open.png", "states": {
            "open": "open.png", "half": "half.png", "closed": "closed.png"
        }, "transition_seconds": 0.12}
        sprite = {"part_states": {"eyes": [
            {"time": 0.0, "state": "open"},
            {"time": 1.0, "state": "half"},
            {"time": 1.2, "state": "closed"},
        ]}}
        before = _active_part_transition(part, sprite, "eyes", 0.94)
        midpoint = _active_part_transition(part, sprite, "eyes", 1.0)
        after = _active_part_transition(part, sprite, "eyes", 1.06)
        self.assertEqual(before[0:2], ("open.png", "half.png"))
        self.assertAlmostEqual(before[2], 0.0)
        self.assertEqual(midpoint[0:2], ("open.png", "half.png"))
        self.assertAlmostEqual(midpoint[2], 0.5)
        self.assertEqual(after[0:2], ("open.png", "half.png"))
        self.assertAlmostEqual(after[2], 1.0)
        self.assertIsNone(_active_part_transition(part, sprite, "eyes", 1.12))

    def test_directional_rim_light_wraps_only_the_lit_silhouette_edge(self):
        layer = Image.new("RGBA", (40, 40), (0, 0, 0, 0))
        ImageDraw.Draw(layer).rectangle((10, 10, 29, 29), fill=(100, 100, 100, 255))
        lit = _apply_character_rim_lighting(layer, {
            "direction": "left", "color": [255, 0, 0],
            "intensity": 0.5, "edge_width": 1, "softness": 0,
        })
        left = lit.getpixel((10, 20))
        right = lit.getpixel((29, 20))
        self.assertGreater(left[0], right[0])
        self.assertEqual(left[3], 255)
        self.assertEqual(right[:3], (100, 100, 100))

    def test_position_based_character_lights_respect_alpha_and_falloff(self):
        layer = Image.new("RGBA", (100, 100), (0, 0, 0, 0))
        ImageDraw.Draw(layer).rectangle((35, 35, 65, 65), fill=(100, 100, 100, 255))
        lit = _apply_character_light_sources(layer, {"sources": [{
            "position": [0.5, 0.5], "radius": 0.3,
            "color": [255, 80, 40], "intensity": 0.8,
        }]})
        center = lit.getpixel((50, 50))
        edge = lit.getpixel((35, 50))
        outside = lit.getpixel((10, 10))
        self.assertGreater(center[0], 100)
        self.assertGreater(center[0], edge[0])
        self.assertEqual(center[3], 255)
        self.assertEqual(outside[3], 0)

    def test_scene_light_source_adds_a_soft_localized_pool(self):
        plate = Image.new("RGBA", (64, 64), (10, 10, 10, 255))
        lit = _apply_scene_light_sources(plate, {"sources": [{
            "position": [0.5, 0.5], "radius": 0.35,
            "color": [255, 180, 100], "intensity": 0.8,
        }]})
        center = lit.getpixel((32, 32))
        corner = lit.getpixel((0, 0))
        self.assertGreater(center[0], corner[0])
        self.assertGreater(center[1], corner[1])

    def test_blink_timeline_rejects_invalid_fps(self):
        with self.assertRaisesRegex(ValueError, "fps"):
            _blink_timeline(5.0, "open", "half", fps=0)


if __name__ == "__main__":
    unittest.main()
