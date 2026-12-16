import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from brand_end_card import SIZES, append_brand_end_card, create_brand_end_card


class BrandEndCardTests(unittest.TestCase):
    def test_creates_all_aspect_ratios_with_visible_gold_branding(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for aspect, expected_size in SIZES.items():
                card = create_brand_end_card(root / (aspect.replace(":", "x") + ".png"), aspect)
                with Image.open(card) as image:
                    self.assertEqual(image.size, expected_size)
                    # Metallic-gold text/emblem pixels must be present, not just a dark blank card.
                    rgb = image.convert("RGB")
                    pixels = rgb.load()
                    gold_pixels = sum(
                        1
                        for y in range(rgb.height)
                        for x in range(rgb.width)
                        for red, green, blue in (pixels[x, y],)
                        if red > 150 and red > green > blue and red - blue > 35
                    )
                    self.assertGreater(gold_pixels, 100)

    def test_rejects_unknown_aspect(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "Unsupported"):
                create_brand_end_card(Path(directory) / "bad.png", "1:1")

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),
                         "FFmpeg/ffprobe are required for the render integration test")
    def test_appends_outro_to_silent_source_without_extending_silence_to_an_hour(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "silent-source.mp4"
            final = root / "branded-final.mp4"
            subprocess.run([
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i", "color=c=black:s=720x1280:r=30",
                "-t", "0.5", "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                str(source)
            ], check=True, capture_output=True, text=True)
            append_brand_end_card(source, final, "9:16", root / "work")
            probe = subprocess.run([
                "ffprobe", "-v", "error", "-show_entries", "format=duration",
                "-show_entries", "stream=codec_type,width,height", "-of", "json", str(final)
            ], check=True, capture_output=True, text=True)
            import json
            metadata = json.loads(probe.stdout)
            duration = float(metadata["format"]["duration"])
            self.assertGreater(duration, 3.0)
            self.assertLess(duration, 4.0)
            self.assertTrue(any(stream["codec_type"] == "audio" for stream in metadata["streams"]))
            video_stream = next(stream for stream in metadata["streams"] if stream["codec_type"] == "video")
            self.assertEqual((video_stream["width"], video_stream["height"]), SIZES["9:16"])


if __name__ == "__main__":
    unittest.main()
