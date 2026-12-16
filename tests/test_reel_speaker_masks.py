import unittest
from services.reel_speaker_masks import SpeakerMaskError, generate_speaker_masks


class ReelSpeakerMaskTests(unittest.TestCase):
    def test_missing_source_fails_before_model_import(self):
        with self.assertRaises(FileNotFoundError):
            generate_speaker_masks("/tmp/untraced-source-does-not-exist.mp4", "/tmp/untraced-masks")

    def test_invalid_fps_fails_before_model_import(self):
        with self.assertRaises(ValueError):
            generate_speaker_masks("/tmp/unused.mp4", "/tmp/untraced-masks", fps=0)


if __name__ == "__main__":
    unittest.main()
