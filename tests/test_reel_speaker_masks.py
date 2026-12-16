import unittest
from services.reel_speaker_masks import (
    build_frame_extraction_command, generate_speaker_masks,
)


class ReelSpeakerMaskTests(unittest.TestCase):
    def test_missing_source_fails_before_model_import(self):
        with self.assertRaises(FileNotFoundError):
            generate_speaker_masks("/tmp/untraced-source-does-not-exist.mp4", "/tmp/untraced-masks")

    def test_invalid_fps_fails_before_model_import(self):
        with self.assertRaises(ValueError):
            generate_speaker_masks("/tmp/unused.mp4", "/tmp/untraced-masks", fps=0)

    def test_frame_extraction_uses_exact_ffmpeg_fps_filter(self):
        command = build_frame_extraction_command(
            "/tmp/source.mp4", "/tmp/frames/frame_%06d.png", 30
        )
        self.assertEqual(command[command.index("-vf") + 1], "fps=30")
        self.assertEqual(command[-1], "/tmp/frames/frame_%06d.png")

    def test_non_integer_source_rate_uses_explicit_output_rate(self):
        command = build_frame_extraction_command(
            "/tmp/source.mp4", "/tmp/frames/frame_%06d.png", 24
        )
        self.assertIn("fps=24", command)


if __name__ == "__main__":
    unittest.main()
