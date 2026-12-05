import json
import tempfile
import unittest
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import patch

from untraced_2d_engine.video_analysis.extract import (
    VideoAnalysisError,
    analyze_video,
    sample_frame_times,
    summarize_probe,
)


class VideoAnalysisTests(unittest.TestCase):
    def test_normalizes_video_and_audio_metadata(self):
        result = summarize_probe({
            "format": {"duration": "12.5"},
            "streams": [
                {"codec_type": "video", "codec_name": "h264", "width": 1920,
                 "height": 1080, "avg_frame_rate": "30/1"},
                {"codec_type": "audio", "codec_name": "aac"},
            ],
        })
        self.assertEqual(result["duration_seconds"], 12.5)
        self.assertEqual((result["width"], result["height"]), (1920, 1080))
        self.assertTrue(result["has_audio"])
        self.assertEqual(result["frame_rate"], "30/1")

    def test_rejects_audio_only_source(self):
        with self.assertRaisesRegex(VideoAnalysisError, "no video stream"):
            summarize_probe({"format": {"duration": "3"}, "streams": [
                {"codec_type": "audio", "codec_name": "aac"}
            ]})

    def test_samples_timestamps_at_fixed_interval_and_near_end(self):
        self.assertEqual(sample_frame_times(5.2, 2.0), [0.0, 2.0, 4.0, 5.199])

    def test_rejects_non_positive_sampling_inputs(self):
        with self.assertRaises(ValueError):
            sample_frame_times(0, 1)
        with self.assertRaises(ValueError):
            sample_frame_times(5, 0)

    def test_analyze_video_writes_manifest_and_extracts_frame_samples(self):
        probe_json = json.dumps({
            "format": {"duration": "2.0"},
            "streams": [{"codec_type": "video", "codec_name": "h264",
                         "width": 640, "height": 360, "avg_frame_rate": "24/1"}],
        })

        def fake_run(command):
            if command[0] == "ffprobe":
                return CompletedProcess(command, 0, stdout=probe_json, stderr="")
            frame = Path(command[-1])
            frame.parent.mkdir(parents=True, exist_ok=True)
            frame.write_bytes(b"sample")
            return CompletedProcess(command, 0, stdout="", stderr="")

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "source.mp4"
            source.write_bytes(b"synthetic-video")
            output = root / "analysis"
            with patch("untraced_2d_engine.video_analysis.extract.shutil.which", return_value="/usr/bin/tool"), patch("untraced_2d_engine.video_analysis.extract._run", side_effect=fake_run), patch("untraced_2d_engine.video_analysis.extract._motion_scores", return_value=[]):
                result = analyze_video(source, output, sample_interval_seconds=1.0)
            self.assertEqual(result["metadata"]["duration_seconds"], 2.0)
            self.assertEqual(result["sampling"]["timestamps_seconds"], [0.0, 1.0, 1.999])
            self.assertEqual(result["sampling"]["frame_count"], 3)
            self.assertTrue(Path(result["manifest_path"]).is_file())
            self.assertEqual(result["capabilities"]["frame_extraction"], "complete")
            self.assertIn("occluded_content_recovery", result["capabilities"])


if __name__ == "__main__":
    unittest.main()
