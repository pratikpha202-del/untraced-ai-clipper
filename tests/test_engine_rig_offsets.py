import tempfile
import unittest
from pathlib import Path

from PIL import Image

from untraced_2d_engine.engine import _draw


class EngineRigOffsetTests(unittest.TestCase):
    def test_authored_part_offsets_are_applied_relative_to_character_root(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            Image.new("RGBA", (3, 3), (255, 0, 0, 255)).save(root / "head.png")
            canvas = Image.new("RGBA", (30, 30), (0, 0, 0, 0))
            characters = {
                "hero": {
                    "rig": [
                        {"id": "head", "asset": "head.png", "x": 5, "y": -2}
                    ]
                }
            }
            _draw(
                canvas, root,
                {"character_id": "hero", "x": 10, "y": 10},
                0.0, characters,
            )
            self.assertEqual(canvas.getpixel((14, 8)), (255, 0, 0, 255))
            self.assertEqual(canvas.getpixel((9, 10)), (0, 0, 0, 0))


if __name__ == "__main__":
    unittest.main()
