"""Tests for deterministic transparent PNG sprite-sequence timing."""
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from untraced_2d_engine.engine import EngineError, render_project
from untraced_2d_engine.sprite_animation import SpriteAnimationError, sequence_frame_path, sprite_sheet_frame_box


class SpriteAnimationTests(unittest.TestCase):
    def test_sequence_uses_source_fps_not_output_fps(self):
        spec = {"frames": ["a.png", "b.png", "c.png"], "fps": 12, "loop": True}
        self.assertEqual(sequence_frame_path(spec, 0.0), "a.png")
        self.assertEqual(sequence_frame_path(spec, 1 / 12), "b.png")
        self.assertEqual(sequence_frame_path(spec, 2 / 12), "c.png")
        self.assertEqual(sequence_frame_path(spec, 3 / 12), "a.png")

    def test_sequence_respects_start_time_and_non_looping_hold(self):
        spec = {"frames": ["a.png", "b.png"], "fps": 10, "start_time": 0.5, "loop": False}
        self.assertEqual(sequence_frame_path(spec, 0.1), "a.png")
        self.assertEqual(sequence_frame_path(spec, 0.59), "a.png")
        self.assertEqual(sequence_frame_path(spec, 0.6), "b.png")
        self.assertEqual(sequence_frame_path(spec, 20), "b.png")

    def test_invalid_sequence_contract_fails_closed(self):
        invalid = [
            {},
            {"frames": []},
            {"frames": ["a.png"], "fps": 0},
            {"frames": ["a.png"], "fps": 121},
            {"frames": ["a.png"], "start_time": -1},
            {"frames": ["a.png", ""]},
        ]
        for spec in invalid:
            with self.subTest(spec=spec), self.assertRaises(SpriteAnimationError):
                sequence_frame_path(spec, 0)

    def test_renderer_composites_sequence_frames_at_source_fps(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            Image.new("RGBA", (1080, 1920), (255, 0, 0, 255)).save(root / "red.png")
            Image.new("RGBA", (1080, 1920), (0, 0, 255, 255)).save(root / "blue.png")
            project = {
                "fps": 24,
                "aspect_ratio": "9:16",
                "scenes": [{
                    "duration": 1,
                    "background": "red.png",
                    "sprites": [{
                        "x": 540, "y": 960, "scale": 1,
                        "animation": {"frames": ["red.png", "blue.png"], "fps": 2, "loop": True},
                    }],
                }],
            }
            project_path = root / "project.json"
            project_path.write_text(__import__("json").dumps(project), encoding="utf-8")
            output = root / "frames"
            result = render_project(project_path, output, fps=4)
            self.assertEqual(result["frames"], 4)
            first = Image.open(output / "frame_000000.png").convert("RGB").getpixel((540, 960))
            second = Image.open(output / "frame_000002.png").convert("RGB").getpixel((540, 960))
            self.assertEqual(first, (255, 0, 0))
            self.assertEqual(second, (0, 0, 255))

    def test_animation_path_still_obeys_project_root_guard(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            Image.new("RGBA", (1080, 1920), (0, 0, 0, 255)).save(root / "bg.png")
            project = {
                "fps": 1, "aspect_ratio": "9:16",
                "scenes": [{
                    "duration": 1, "background": "bg.png",
                    "sprites": [{"animation": {"frames": ["../outside.png"], "fps": 1}}],
                }],
            }
            path = root / "project.json"
            path.write_text(__import__("json").dumps(project), encoding="utf-8")
            with self.assertRaises(EngineError):
                render_project(path, root / "frames", fps=1)


    def test_sprite_sheet_grid_frame_selection_supports_row_and_column_major(self):
        spec = {"asset": "sheet.png", "columns": 2, "rows": 2, "frame_count": 4, "fps": 2, "loop": False}
        self.assertEqual(sprite_sheet_frame_box(spec, 0.0, (200, 100)), (0, 0, 100, 50))
        self.assertEqual(sprite_sheet_frame_box(spec, 0.5, (200, 100)), (100, 0, 200, 50))
        self.assertEqual(sprite_sheet_frame_box(spec, 1.0, (200, 100)), (0, 50, 100, 100))
        column_major = {**spec, "order": "column_major"}
        self.assertEqual(sprite_sheet_frame_box(column_major, 0.5, (200, 100)), (0, 50, 100, 100))

    def test_sprite_sheet_renderer_crops_the_active_cell_at_source_fps(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sheet = Image.new("RGBA", (200, 100), (0, 0, 0, 0))
            from PIL import ImageDraw
            draw = ImageDraw.Draw(sheet)
            draw.rectangle((0, 0, 99, 49), fill=(255, 0, 0, 255))
            draw.rectangle((100, 0, 199, 49), fill=(0, 255, 0, 255))
            draw.rectangle((0, 50, 99, 99), fill=(0, 0, 255, 255))
            draw.rectangle((100, 50, 199, 99), fill=(255, 255, 0, 255))
            sheet.save(root / "sheet.png")
            Image.new("RGBA", (1080, 1920), (8, 8, 8, 255)).save(root / "bg.png")
            project = {
                "fps": 4, "aspect_ratio": "9:16",
                "scenes": [{
                    "duration": 1, "background": "bg.png",
                    "sprites": [{
                        "x": 540, "y": 960, "scale": 1,
                        "sprite_sheet": {"asset": "sheet.png", "columns": 2, "rows": 2,
                                         "frame_count": 4, "fps": 2, "loop": True}
                    }]
                }]
            }
            path = root / "project.json"
            path.write_text(__import__("json").dumps(project), encoding="utf-8")
            output = root / "frames"
            render_project(path, output, fps=4)
            colors = [
                Image.open(output / f"frame_{index:06d}.png").convert("RGB").getpixel((540, 960))
                for index in range(4)
            ]
            self.assertEqual(colors, [(255, 0, 0), (255, 0, 0), (0, 255, 0), (0, 255, 0)])

    def test_invalid_sprite_sheet_grid_fails_closed(self):
        invalid = [
            {"asset": "sheet.png", "columns": 0, "rows": 2},
            {"asset": "sheet.png", "columns": 2, "rows": 2, "frame_count": 5},
            {"asset": "sheet.png", "columns": 2, "rows": 2, "order": "diagonal"},
        ]
        for spec in invalid:
            with self.subTest(spec=spec), self.assertRaises(SpriteAnimationError):
                sprite_sheet_frame_box(spec, 0, (200, 100))


    def test_named_character_pack_clip_selects_its_png_sequence(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            Image.new("RGBA", (1080, 1920), (8, 8, 8, 255)).save(root / "bg.png")
            Image.new("RGBA", (40, 40), (255, 255, 255, 255)).save(root / "neutral.png")
            Image.new("RGBA", (40, 40), (255, 0, 0, 255)).save(root / "walk_1.png")
            Image.new("RGBA", (40, 40), (0, 255, 0, 255)).save(root / "walk_2.png")
            project = {
                "fps": 4, "aspect_ratio": "9:16",
                "characters": {
                    "hero": {
                        "expressions": {"neutral": "neutral.png"},
                        "animation_clips": {
                            "walk": {"frames": ["walk_1.png", "walk_2.png"], "fps": 2, "loop": True}
                        }
                    }
                },
                "scenes": [{
                    "duration": 1, "background": "bg.png",
                    "sprites": [{"character_id": "hero", "clip": "walk", "x": 540, "y": 960, "scale": 1}]
                }]
            }
            path = root / "project.json"
            path.write_text(__import__("json").dumps(project), encoding="utf-8")
            output = root / "frames"
            render_project(path, output, fps=4)
            first = Image.open(output / "frame_000000.png").convert("RGB").getpixel((540, 960))
            third = Image.open(output / "frame_000002.png").convert("RGB").getpixel((540, 960))
            self.assertEqual(first, (255, 0, 0))
            self.assertEqual(third, (0, 255, 0))

    def test_unknown_named_character_clip_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            Image.new("RGBA", (1080, 1920), (8, 8, 8, 255)).save(root / "bg.png")
            Image.new("RGBA", (40, 40), (255, 255, 255, 255)).save(root / "neutral.png")
            project = {
                "fps": 1, "aspect_ratio": "9:16",
                "characters": {"hero": {"expressions": {"neutral": "neutral.png"}, "animation_clips": {}}},
                "scenes": [{
                    "duration": 1, "background": "bg.png",
                    "sprites": [{"character_id": "hero", "clip": "run", "x": 540, "y": 960}]
                }]
            }
            path = root / "project.json"
            path.write_text(__import__("json").dumps(project), encoding="utf-8")
            with self.assertRaises(EngineError):
                render_project(path, root / "frames", fps=1)


if __name__ == "__main__":
    unittest.main()


    def test_sprite_sheet_rejects_non_divisible_source_dimensions(self):
        with self.assertRaises(SpriteAnimationError):
            sprite_sheet_frame_box(
                {"asset": "sheet.png", "columns": 3, "rows": 2, "frame_count": 6},
                0.0,
                (200, 100),
            )
