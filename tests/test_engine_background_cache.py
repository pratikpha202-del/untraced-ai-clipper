import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from untraced_2d_engine.engine import _scene_background


class SceneBackgroundCacheTests(unittest.TestCase):
    def test_base_background_is_opened_once_and_each_frame_gets_a_copy(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            background_path = root / "background.png"
            Image.new("RGB", (8, 8), (20, 40, 60)).save(background_path)
            scene = {"background": "background.png"}
            cache = {}

            original_open = Image.open
            with patch(
                "untraced_2d_engine.engine.Image.open",
                wraps=original_open,
            ) as open_image:
                first = _scene_background(scene, root, (8, 8), 0.0, 0, cache)
                first.putpixel((0, 0), (255, 0, 0, 255))
                second = _scene_background(scene, root, (8, 8), 1.0, 60, cache)

            self.assertEqual(open_image.call_count, 1)
            self.assertEqual(second.getpixel((0, 0)), (20, 40, 60, 255))
            self.assertIsNot(first, second)


if __name__ == "__main__":
    unittest.main()
