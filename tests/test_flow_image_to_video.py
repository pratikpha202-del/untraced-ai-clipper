"""Tests for Flow first-frame image-to-video prompt compilation."""
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest import mock

from tools.flow_connector import _video_files, compile_motion_prompt, run_scene_video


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

    def test_run_scene_video_uses_saved_still_as_first_frame_and_uploads_clip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            images = root / "flow_images"
            images.mkdir()
            image = images / "scene-001.png"
            image.write_bytes(b"fake-png")
            uploaded = []
            storage = types.SimpleNamespace(
                storage_configured=lambda: True,
                upload_file=lambda path, key: uploaded.append((Path(path).name, key)),
            )
            commands = []

            def fake_run(command, **kwargs):
                commands.append(command)
                output_dir = Path(command[command.index("--out") + 1])
                (output_dir / "scene.mp4").write_bytes(b"fake-mp4")
                return types.SimpleNamespace(returncode=0, stdout="", stderr="")

            scene = {
                "scene": 1,
                "local_filename": image.name,
                "action": "the character turns and takes two natural steps",
                "emotion": "quiet determination",
                "camera": "gentle tracking shot",
            }
            with mock.patch.dict(sys.modules, {"services.storage": storage}):
                video_path, video_key = run_scene_video(
                    scene, "project-1", images, "default", run=fake_run,
                    flow_characters=["hero-reference"], flow_project="project-1",
                )
            self.assertEqual(video_path.read_bytes(), b"fake-mp4")
            self.assertEqual(video_key, "projects/project-1/flow_videos/scene-001.mp4")
            command = commands[0]
            self.assertEqual(command[1], "video")
            self.assertEqual(command[command.index("--start-frame") + 1], str(image))
            self.assertIn("the character turns and takes two natural steps", command[command.index("--prompt") + 1])
            self.assertIn("hero-reference", command)
            self.assertEqual(uploaded, [("scene-001.mp4", video_key)])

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
