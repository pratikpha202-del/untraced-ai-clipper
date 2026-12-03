import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from untraced_2d_engine.engine import EngineError, render_project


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
