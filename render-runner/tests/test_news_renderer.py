import tempfile
import json
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

from news_renderer import NewsRenderError, validate_news_sources, render_news_video, build_news_description


class NewsRendererTests(unittest.TestCase):
    def test_news_description_includes_x_post_credit_and_url(self):
        description = build_news_description("Match update", "India won the match.", [{
            "credit": "Official team account", "post_url": "https://x.com/team/status/123",
            "source_url": "https://pbs.twimg.com/media/photo.jpg"
        }])
        self.assertIn("Sources & image credits:", description)
        self.assertIn("Official team account", description)
        self.assertIn("https://x.com/team/status/123", description)
        self.assertIn("India won the match.", description)

    def test_news_job_entrypoint_compiles(self):
        import py_compile
        job = Path(__file__).resolve().parents[1] / "news_job.py"
        py_compile.compile(str(job), doraise=True)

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

    def test_accepts_editorial_reporting_with_visible_attribution_and_basis(self):
        with tempfile.TemporaryDirectory() as tmp:
            media = Path(tmp) / "photo.jpg"
            media.write_bytes(b"image")
            result = validate_news_sources([{
                "path": str(media), "source_url": "https://pbs.twimg.com/media/example.jpg",
                "rights": "editorial_reporting", "editorial_basis": "india_current_events_reporting_review_required",
                "credit": "Official team account", "post_url": "https://x.com/example/status/123"
            }])
            self.assertEqual(result[0]["rights"], "editorial_reporting")
            self.assertEqual(result[0]["post_url"], "https://x.com/example/status/123")

    def test_rejects_editorial_reporting_without_post_credit(self):
        with tempfile.TemporaryDirectory() as tmp:
            media = Path(tmp) / "photo.jpg"
            media.write_bytes(b"image")
            with self.assertRaisesRegex(NewsRenderError, "requires a declared basis"):
                validate_news_sources([{
                    "path": str(media), "source_url": "https://pbs.twimg.com/media/example.jpg",
                    "rights": "editorial_reporting"
                }])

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
            self.assertFalse(result["source_credits_burned_in"])
            self.assertFalse(result["burned_in_subtitles"])
            self.assertFalse(result["stadium_crowd_audio"])
            ffmpeg_command = mocked.call_args_list[-1].args[0]
            self.assertIn("libx264", ffmpeg_command)
            self.assertFalse(any("subtitles=" in str(part) for part in ffmpeg_command))
            self.assertIn("news.mp4", ffmpeg_command[-1])

    def test_rejects_invalid_aspect(self):
        with self.assertRaisesRegex(NewsRenderError, "aspect"):
            render_news_video([], "narration.wav", "captions.srt", "out.mp4", aspect="1:1")


    def test_real_ffmpeg_smoke_render_with_generated_test_assets(self):
        if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
            self.skipTest("FFmpeg tools are not installed")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            visual = root / "test_pattern.mp4"
            audio = root / "narration.wav"
            subtitle = root / "captions.srt"
            output = root / "news_smoke.mp4"
            subprocess.run([
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i", "testsrc=size=320x240:rate=24",
                "-t", "2", "-pix_fmt", "yuv420p", str(visual)
            ], check=True, capture_output=True)
            subprocess.run([
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
                "-c:a", "pcm_s16le", str(audio)
            ], check=True, capture_output=True)
            subtitle.write_text(
                "1\n00:00:00,000 --> 00:00:01,800\nनमस्कार\n",
                encoding="utf-8"
            )
            result = render_news_video(
                [{"path": str(visual), "source_url": "https://example.test/generated-fixture",
                  "rights": "owned", "credit": "Synthetic CI fixture"}],
                audio, subtitle, output, aspect="9:16"
            )
            self.assertTrue(result["ok"])
            self.assertGreater(output.stat().st_size, 1024)
            probe = subprocess.run([
                "ffprobe", "-v", "error", "-show_entries", "stream=codec_name,width,height",
                "-of", "json", str(output)
            ], check=True, capture_output=True, text=True)
            streams = json.loads(probe.stdout)["streams"]
            video_stream = next(stream for stream in streams if stream["codec_name"] == "h264")
            self.assertEqual((video_stream["width"], video_stream["height"]), (1080, 1920))


if __name__ == "__main__":
    unittest.main()
