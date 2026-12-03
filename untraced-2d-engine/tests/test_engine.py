import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from untraced_2d_engine.engine import EngineError, _draw_layer, _motion, render_project


class EngineTests(unittest.TestCase):
    def test_renders_frames_and_interpolates_keyframes(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "assets").mkdir()
            Image.new("RGBA", (64, 64), (20, 30, 40, 255)).save(root / "assets" / "bg.png")
            Image.new("RGBA", (12, 12), (255, 0, 0, 255)).save(root / "assets" / "sprite.png")
            project = {"fps": 2, "scenes": [{"duration": 1, "background": "assets/bg.png", "sprites": [
                {"asset": "assets/sprite.png", "x": 30, "y": 30,
                 "keyframes": [{"time": 0, "x": 20}, {"time": 1, "x": 40}]}
            ]}]}
            project_path = root / "project.json"
            project_path.write_text(json.dumps(project), encoding="utf-8")
            result = render_project(project_path, root / "out", aspect="4:5", fps=2)
            self.assertEqual(result["frames"], 2)
            self.assertEqual((result["width"], result["height"]), (1080, 1350))
            self.assertTrue((root / "out" / "frame_000001.png").is_file())

    def test_sprite_can_extend_beyond_canvas_edges(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            Image.new("RGBA", (20, 20), (0, 0, 0, 255)).save(root / "bg.png")
            Image.new("RGBA", (12, 12), (255, 0, 0, 255)).save(root / "sprite.png")
            project = {"fps": 1, "scenes": [{"duration": 1, "background": "bg.png", "sprites": [
                {"asset": "sprite.png", "x": 0, "y": 10}
            ]}]}
            path = root / "project.json"
            path.write_text(json.dumps(project), encoding="utf-8")
            render_project(path, root / "out", aspect="4:5", fps=1)
            frame = Image.open(root / "out" / "frame_000000.png").convert("RGBA")
            self.assertEqual(frame.getpixel((0, 10))[0], 255)

    def test_timed_sprite_states_switch_assets(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            Image.new("RGBA", (20, 20), (0, 0, 0, 255)).save(root / "bg.png")
            Image.new("RGBA", (4, 4), (255, 0, 0, 255)).save(root / "red.png")
            Image.new("RGBA", (4, 4), (0, 255, 0, 255)).save(root / "green.png")
            project = {"fps": 2, "scenes": [{"duration": 1, "background": "bg.png", "sprites": [
                {"asset": "red.png", "x": 10, "y": 10, "states": [
                    {"time": 0, "asset": "red.png"}, {"time": 0.5, "asset": "green.png"}
                ]}
            ]}]}
            path = root / "project.json"
            path.write_text(json.dumps(project), encoding="utf-8")
            render_project(path, root / "out", aspect="4:5", fps=2)
            second = Image.open(root / "out" / "frame_000001.png").convert("RGBA")
            # Sprite is centered at (10, 10); canvas center is unrelated.
            self.assertEqual(second.getpixel((10, 10))[:3], (0, 255, 0))


    def test_character_identity_lock_resolves_registered_expressions(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            Image.new("RGBA", (20, 20), (0, 0, 0, 255)).save(root / "bg.png")
            Image.new("RGBA", (4, 4), (255, 0, 0, 255)).save(root / "hero_neutral.png")
            Image.new("RGBA", (4, 4), (0, 255, 0, 255)).save(root / "hero_sad.png")
            project = {
                "fps": 1,
                "characters": {"hero_v1": {"identity_lock": True, "expressions": {
                    "neutral": "hero_neutral.png", "sad": "hero_sad.png"
                }}},
                "scenes": [
                    {"duration": 1, "background": "bg.png", "sprites": [
                        {"character_id": "hero_v1", "expression": "neutral", "x": 10, "y": 10}
                    ]},
                    {"duration": 1, "background": "bg.png", "sprites": [
                        {"character_id": "hero_v1", "expression": "sad", "x": 10, "y": 10}
                    ]}
                ]
            }
            path = root / "project.json"
            path.write_text(json.dumps(project), encoding="utf-8")
            render_project(path, root / "out", aspect="4:5", fps=1)
            first = Image.open(root / "out" / "frame_000000.png").convert("RGBA")
            second = Image.open(root / "out" / "frame_000001.png").convert("RGBA")
            self.assertEqual(first.getpixel((10, 10))[:3], (255, 0, 0))
            self.assertEqual(second.getpixel((10, 10))[:3], (0, 255, 0))

    def test_rejects_unknown_character_identity(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            Image.new("RGBA", (8, 8), (0, 0, 0, 255)).save(root / "bg.png")
            project = {"scenes": [{"duration": 1, "background": "bg.png", "sprites": [
                {"character_id": "missing_hero", "expression": "neutral", "x": 4, "y": 4}
            ]}]}
            path = root / "project.json"
            path.write_text(json.dumps(project), encoding="utf-8")
            with self.assertRaisesRegex(EngineError, "unknown character_id"):
                render_project(path, root / "out", aspect="4:5", fps=1)


    def test_crossfade_overlaps_adjacent_scenes_without_hard_cut(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            Image.new("RGBA", (8, 8), (255, 0, 0, 255)).save(root / "red.png")
            Image.new("RGBA", (8, 8), (0, 0, 255, 255)).save(root / "blue.png")
            project = {"fps": 4, "transition": {"type": "crossfade", "duration": 0.5}, "scenes": [
                {"duration": 1, "background": "red.png", "sprites": []},
                {"duration": 1, "background": "blue.png", "sprites": []}
            ]}
            path = root / "project.json"
            path.write_text(json.dumps(project), encoding="utf-8")
            result = render_project(path, root / "out", aspect="4:5", fps=4)
            self.assertEqual(result["frames"], 6)
            blend = Image.open(root / "out" / "frame_000002.png").convert("RGBA")
            red, green, blue, _ = blend.getpixel((540, 675))
            self.assertGreater(red, 0)
            self.assertGreater(blue, 0)
            self.assertEqual(green, 0)

    def test_motion_uses_smoothstep_easing_by_default(self):
        state = _motion({"x": 0, "keyframes": [{"time": 0, "x": 0}, {"time": 1, "x": 10}]}, 0.25)
        self.assertAlmostEqual(state["x"], 1.5625)


    def test_project_locked_character_rig_animates_named_parts(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            Image.new("RGBA", (8, 8), (0, 0, 0, 255)).save(root / "bg.png")
            Image.new("RGBA", (4, 4), (255, 0, 0, 255)).save(root / "body.png")
            Image.new("RGBA", (4, 4), (0, 255, 0, 255)).save(root / "arm.png")
            project = {
                "fps": 1,
                "characters": {"hero_v1": {"identity_lock": True, "rig": [
                    {"id": "body", "asset": "body.png", "x": 0, "y": 0},
                    {"id": "right_arm", "asset": "arm.png", "x": 10, "y": 0}
                ]}},
                "scenes": [{"duration": 2, "background": "bg.png", "sprites": [{
                    "character_id": "hero_v1", "x": 540, "y": 675,
                    "part_motion": {"right_arm": {
                        "keyframes": [{"time": 0, "x": 10, "rotation": 0},
                                      {"time": 1, "x": 30, "rotation": 25}]
                    }}
                }]}]
            }
            path = root / "project.json"
            path.write_text(json.dumps(project), encoding="utf-8")
            render_project(path, root / "out", aspect="4:5", fps=1)
            first = Image.open(root / "out" / "frame_000000.png").convert("RGBA")
            second = Image.open(root / "out" / "frame_000001.png").convert("RGBA")
            self.assertEqual(first.getpixel((540, 675))[:3], (255, 0, 0))
            self.assertEqual(first.getpixel((550, 675))[:3], (0, 255, 0))
            self.assertEqual(second.getpixel((570, 675))[:3], (0, 255, 0))

    def test_rig_rotation_keeps_joint_pivot_fixed(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            layer = Image.new("RGBA", (20, 10), (0, 0, 0, 0))
            from PIL import ImageDraw
            ImageDraw.Draw(layer).ellipse((0, 3, 4, 7), fill=(255, 0, 0, 255))
            layer.save(root / "arm.png")
            canvas = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
            _draw_layer(canvas, root, "arm.png", 30, 30, 1, 90, 1, [2, 5])
            # The marked shoulder joint stays at the requested world anchor.
            self.assertGreater(canvas.getpixel((30, 30))[0], 200)

    def test_rig_rejects_pivot_outside_layer(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            Image.new("RGBA", (10, 10), (255, 0, 0, 255)).save(root / "arm.png")
            canvas = Image.new("RGBA", (32, 32), (0, 0, 0, 0))
            with self.assertRaisesRegex(EngineError, "pivot must be inside"):
                _draw_layer(canvas, root, "arm.png", 16, 16, 1, 20, 1, [20, 5])

    def test_rig_rejects_unknown_part_motion_id(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            Image.new("RGBA", (8, 8), (0, 0, 0, 255)).save(root / "bg.png")
            Image.new("RGBA", (4, 4), (255, 0, 0, 255)).save(root / "body.png")
            project = {"characters": {"hero_v1": {"rig": [
                {"id": "body", "asset": "body.png"}
            ]}}, "scenes": [{"duration": 1, "background": "bg.png", "sprites": [{
                "character_id": "hero_v1", "x": 4, "y": 4,
                "part_motion": {"unknown_arm": {"rotation": 30}}
            }]}]}
            path = root / "project.json"
            path.write_text(json.dumps(project), encoding="utf-8")
            with self.assertRaisesRegex(EngineError, "unknown rig part motion ids"):
                render_project(path, root / "out", aspect="4:5", fps=1)

    def test_rejects_unknown_aspect(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "project.json"
            path.write_text('{"scenes": [{"duration": 1, "background": "x.png"}]}', encoding="utf-8")
            with self.assertRaises(EngineError):
                render_project(path, Path(temp) / "out", aspect="1:1")

    def test_rejects_asset_path_traversal(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            Image.new("RGBA", (8, 8)).save(root / "outside.png")
            (root / "assets").mkdir()
            Image.new("RGBA", (8, 8)).save(root / "assets" / "bg.png")
            project = {"scenes": [{"duration": 1, "background": "assets/bg.png", "sprites": [
                {"asset": "../outside.png"}
            ]}]}
            path = root / "project.json"
            path.write_text(json.dumps(project), encoding="utf-8")
            with self.assertRaises(EngineError):
                render_project(path, root / "out")


if __name__ == "__main__":
    unittest.main()
