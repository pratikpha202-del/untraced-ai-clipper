"""Tests for Flow first-frame image-to-video prompt compilation."""
from pathlib import Path
import tempfile
import unittest

from tools.flow_connector import _video_files, compile_motion_prompt


class FlowImageToVideoTests(unittest.TestCase):
    def test_motion_prompt_prioritizes_physical_acting_and_identity_lock(self):
        prompt = compile_motion_prompt({
            "prompt": "A young man in a moonlit bedroom holding a phone.",
            "action": "his thumb stops, shoulders tense, then he slowly looks up",
            "emotion": "concern turns into restrained shock",
            "camera": "slow controlled push-in to an emotional close-up",
            "continuity_notes": "same face, hair, navy hoodie and proportions",
        })
        self.assertIn("Physical action:", prompt)
        self.assertIn("shoulders tense", prompt)
        self.assertIn("Facial acting and emotion:", prompt)
        self.assertIn("slow controlled push-in", prompt)
        self.assertIn("Preserve the original character face", prompt)
        self.assertIn("no face or outfit morphing", prompt)

    def test_motion_prompt_uses_explicit_motion_prompt_first(self):
        prompt = compile_motion_prompt({
            "motion_prompt": "the girl reaches for the door handle and opens it",
            "action": "fallback action should not be used",
        })
        self.assertIn("reaches for the door handle", prompt)
        self.assertNotIn("fallback action", prompt)

    def test_motion_prompt_rejects_scene_without_visual_direction(self):
        with self.assertRaisesRegex(ValueError, "needs action"):
            compile_motion_prompt({"scene": 1})

    def test_video_file_discovery_ignores_images_and_nested_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "scene.mp4").write_bytes(b"video")
            (root / "preview.png").write_bytes(b"image")
            (root / "clip.webm").write_bytes(b"video")
            nested = root / "nested"
            nested.mkdir()
            (nested / "ignored.mp4").write_bytes(b"video")
            self.assertEqual(
                {path.name for path in _video_files(root)},
                {"scene.mp4", "clip.webm"},
            )


if __name__ == "__main__":
    unittest.main()
