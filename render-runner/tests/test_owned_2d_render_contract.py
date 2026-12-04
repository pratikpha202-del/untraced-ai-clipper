import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "render-runner"))

from app import RenderRequest, _safe_asset_destination


class Owned2DRenderContractTests(unittest.TestCase):
    def test_render_request_accepts_explicit_animation_project_and_assets(self):
        request = RenderRequest(
            project={"project_id": "story", "voice": {"file_id": "voice-id"}},
            chat_id=123,
            callback_ref="abcd1234",
            aspect="9:16",
            animation_project={
                "title": "Story", "fps": 24, "aspect_ratio": "9:16",
                "characters": {}, "scenes": [{"id": "shot-1", "duration": 2,
                    "background": "backgrounds/platform.png", "sprites": []}],
            },
            animation_assets={"backgrounds/platform.png": "background-id"},
        )
        self.assertEqual(request.animation_assets["backgrounds/platform.png"], "background-id")
        self.assertEqual(len(request.animation_project["scenes"]), 1)

    def test_asset_paths_are_kept_inside_project_root(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            target = _safe_asset_destination(root, "characters/lead/head.png")
            self.assertEqual(target, root / "characters" / "lead" / "head.png")
            self.assertTrue(root.resolve() in target.parents)

    def test_absolute_parent_and_windows_paths_are_rejected(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for unsafe in ("../outside.png", "characters/../../outside.png",
                           "/tmp/outside.png", r"characters\\head.png"):
                with self.subTest(path=unsafe):
                    with self.assertRaises(ValueError):
                        _safe_asset_destination(root, unsafe)

    def test_animation_mode_requires_both_project_and_asset_map(self):
        request = RenderRequest(
            project={"project_id": "story", "voice": {"file_id": "voice-id"}},
            chat_id=123, callback_ref="abcd1234", aspect="9:16",
            animation_project={"scenes": []},
        )
        self.assertIsNotNone(request.animation_project)
        self.assertIsNone(request.animation_assets)


if __name__ == "__main__":
    unittest.main()
