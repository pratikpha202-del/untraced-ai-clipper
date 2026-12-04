import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "render-runner"))

from animation_assets import safe_asset_destination


class Owned2DRenderContractTests(unittest.TestCase):
    def test_asset_paths_are_kept_inside_project_root(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            target = safe_asset_destination(root, "characters/lead/head.png")
            self.assertEqual(target, root / "characters" / "lead" / "head.png")
            self.assertTrue(root.resolve() in target.parents)

    def test_absolute_parent_and_windows_paths_are_rejected(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for unsafe in ("../outside.png", "characters/../../outside.png",
                           "/tmp/outside.png", r"characters\\head.png"):
                with self.subTest(path=unsafe):
                    with self.assertRaises(ValueError):
                        safe_asset_destination(root, unsafe)




if __name__ == "__main__":
    unittest.main()
