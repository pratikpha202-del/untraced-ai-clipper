import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

from news_renderer import NewsRenderError, validate_news_sources, render_news_video


class NewsRendererTests(unittest.TestCase):
    def test_rejects_unlicensed_visuals(self):
        with tempfile.TemporaryDirectory() as tmp:
            media = Path(tmp) / "clip.mp4"
            media.write_bytes(b"video")
            with self.assertRaisesRegex(NewsRenderError, "no verified reuse permission"):
                validate_news_sources([{"path": str(media), "source_url": "https://example.com/clip"}])

    def test_rejects_missing_source_url(self):
        with tempfile.TemporaryDirectory() as tmp:
            media = Path(tmp) / "clip.mp4"
            media.write_bytes(b"video")
            with self.assertRaisesRegex(NewsRenderError, "source_url"):
                validate_news_sources([{"path": str(media), "rights": "licensed"}])

    def test_accepts_explicitly_licensed_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            media = Path(tmp) / "clip.mp4"
            media.write_bytes(b"video")
            result = validate_news_sources([{
                "path": str(media), "source_url": "https://example.com/licence",
                "rights": "licensed", "credit": "Example"
            }])
            self.assertEqual(result[0]["rights"], "licensed")

    def test_news_render_is_separate_and_builds_ffmpeg_job(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            visual = root / "clip.mp4"
            audio = root / "narration.wav"
            subtitle = root / "captions.srt"
            output = root / "news.mp4"
            visual.write_bytes(b"visual")
            audio.write_bytes(b"audio" * 20)
            subtitle.write_text("1\n00:00:00,000 --> 00:00:01,000\nनमस्कार\n", encoding="utf-8")
            probe = MagicMock(stdout="10.0")
            def run(command, **kwargs):
                if command[0] == "ffprobe":
                    return probe
                output.write_bytes(b"x" * 2048)
                return MagicMock(stdout="", stderr="")
            with patch("news_renderer.subprocess.run", side_effect=run) as mocked:
                result = render_news_video(
                    [{"path": str(visual), "source_url": "https://example.com/licensed",
                      "rights": "licensed"}],
                    audio, subtitle, output, aspect="9:16"
                )
            self.assertTrue(result["ok"])
            self.assertEqual(result["renderer"], "news_cpu_ffmpeg")
            self.assertFalse(result["presenter_overlay"])
            ffmpeg_command = mocked.call_args_list[-1].args[0]
            self.assertIn("libx264", ffmpeg_command)
            self.assertIn("news.mp4", ffmpeg_command[-1])

    def test_rejects_invalid_aspect(self):
        with self.assertRaisesRegex(NewsRenderError, "aspect"):
            render_news_video([], "narration.wav", "captions.srt", "out.mp4", aspect="1:1")


if __name__ == "__main__":
    unittest.main()
