import json
import subprocess
import tempfile
import unittest
from pathlib import Path

try:
    import numpy as np
    from reels_studio_engine import _caption_frame, _fit_zoom, _fraction, _phrases, analyze_style, render_reel
    MEDIA_DEPS_AVAILABLE = True
except ImportError:
    np = None
    MEDIA_DEPS_AVAILABLE = False


@unittest.skipUnless(MEDIA_DEPS_AVAILABLE, "CPU media dependencies are installed by the dedicated Reels Studio CI job")
class ReelsStudioEngineTests(unittest.TestCase):
    def test_fraction_and_phrase_fallback(self):
        self.assertAlmostEqual(_fraction("30000/1001"), 29.97002997, places=5)
        phrases = _phrases("पहिला भाग. दुसरा भाग!", 8.0)
        self.assertEqual(len(phrases), 2)
        self.assertEqual(phrases[0]["start"], 0.0)
        self.assertAlmostEqual(phrases[-1]["end"], 8.0)

    def test_empty_caption_does_not_draw_an_overlay(self):
        frame = np.full((1920, 1080, 3), 80, dtype=np.uint8)
        result = _caption_frame(frame, "", "lower_third", None)
        self.assertTrue(np.array_equal(result, frame))

    def test_zoom_always_outputs_vertical_canvas(self):
        source = np.zeros((720, 1280, 3), dtype=np.uint8)
        result = _fit_zoom(source, 1.5, 0.4)
        self.assertEqual(result.shape, (1920, 1080, 3))

    def _make_video(self, path: Path, seconds: int = 5):
        subprocess.run([
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", f"testsrc2=size=320x180:rate=12:duration={seconds}",
            "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
            "-t", str(seconds), "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-c:a", "aac", str(path)
        ], check=True)

    def test_style_analysis_writes_style_sheet(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            refs = root / "style_reference"
            refs.mkdir()
            self._make_video(refs / "reference.mp4", 3)
            output = root / "style_sheet.json"
            result = analyze_style(refs, output)
            self.assertEqual(result["reference_count"], 1)
            self.assertIn("motion_profile", result)
            self.assertIn("audio_energy", result)
            self.assertTrue(output.is_file())
            self.assertEqual(json.loads(output.read_text())["caption_placement"], result["caption_placement"])

    def test_cpu_render_exports_1080x1920_with_audio(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = root / "raw_videos"
            exports = root / "export"
            raw.mkdir()
            exports.mkdir()
            self._make_video(raw / "clip.mp4", 5)
            audio = root / "voice.wav"
            subprocess.run([
                "ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                "sine=frequency=660:duration=5", "-c:a", "pcm_s16le", str(audio)
            ], check=True)
            result = render_reel(
                "ही पंधरा सेकंदांची चाचणी आहे.", language="mr",
                raw_dir=raw, output_dir=exports, audio_path=audio,
                duration_seconds=8, branding="UNTRACED"
            )
            self.assertTrue(result.is_file())
            metadata = subprocess.run([
                "ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height",
                "-of", "json", str(result)
            ], check=True, capture_output=True, text=True)
            streams = json.loads(metadata.stdout)["streams"]
            video = next(item for item in streams if item["codec_type"] == "video")
            self.assertEqual((video["width"], video["height"]), (1080, 1920))
            self.assertTrue(any(item["codec_type"] == "audio" for item in streams))


if __name__ == "__main__":
    unittest.main()
