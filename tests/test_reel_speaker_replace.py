from pathlib import Path
import tempfile
import unittest

from PIL import Image

from services.reel_speaker_replace import (
    SpeakerReplacementError,
    _frame_path,
    _load_rgb,
    compose_speaker_replacement,
)


class ReelSpeakerReplacementTests(unittest.TestCase):
    def test_frame_paths_are_one_based_and_zero_padded(self):
        self.assertEqual(_frame_path(Path("/tmp/masks"), 1).name, "frame_000001.png")
        self.assertEqual(_frame_path(Path("/tmp/masks"), 123).name, "frame_000123.png")

    def test_load_rgb_rejects_wrong_dimensions(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "frame.png"
            Image.new("RGB", (10, 10), "white").save(path)
            with self.assertRaises(SpeakerReplacementError):
                _load_rgb(path, (20, 20))

    def test_compose_requires_mask_and_character_directories(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source.mp4"
            source.write_bytes(b"placeholder")
            with self.assertRaises(SpeakerReplacementError):
                compose_speaker_replacement(
                    str(source), str(root / "out.mp4"),
                    str(root / "missing_masks"), str(root / "missing_character"),
                )


if __name__ == "__main__":
    unittest.main()
