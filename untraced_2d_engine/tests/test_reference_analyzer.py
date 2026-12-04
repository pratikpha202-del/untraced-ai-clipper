import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

from untraced_2d_engine.reference_analyzer import (
    ReferenceAnalysisError,
    _build_shots,
    _parse_rate,
    _probe,
    _detect_cut_times,
    analyze_reference_video,
)


class ReferenceAnalyzerTests(unittest.TestCase):
    def test_parse_rate_handles_fraction_and_invalid_values(self):
        self.assertAlmostEqual(_parse_rate("24000/1001"), 23.976, places=3)
        self.assertIsNone(_parse_rate("0/0"))
        self.assertIsNone(_parse_rate("N/A"))

    def test_build_shots_creates_intervals_and_filters_tiny_cuts(self):
        shots = _build_shots(10.0, [0.0, 3.0, 3.2, 7.5, 10.0], 0.6)
        self.assertEqual(len(shots), 3)
        self.assertEqual(shots[0]["start_seconds"], 0.0)
        self.assertEqual(shots[0]["end_seconds"], 3.0)
        self.assertEqual(shots[1]["sample_seconds"], 5.25)
        self.assertEqual(shots[-1]["end_seconds"], 10.0)

    def test_build_shots_rejects_invalid_durations(self):
        with self.assertRaises(ValueError):
            _build_shots(0, [], 0.5)
        with self.assertRaises(ValueError):
            _build_shots(2, [], 0)

    @patch("untraced_2d_engine.reference_analyzer.subprocess.run")
    def test_probe_reads_video_stream_and_fractional_fps(self, run):
        run.return_value = MagicMock(stdout=json.dumps({
            "format": {"duration": "48.0833"},
            "streams": [{"codec_type": "audio"}, {
                "codec_type": "video", "width": 480, "height": 854,
                "avg_frame_rate": "24/1", "r_frame_rate": "24/1"
            }]
        }))
        with tempfile.TemporaryDirectory() as directory:
            video = Path(directory) / "ref.mov"
            video.touch()
            data = _probe(video, "ffprobe")
        self.assertEqual(data["width"], 480)
        self.assertEqual(data["height"], 854)
        self.assertEqual(data["fps"], 24.0)
        self.assertAlmostEqual(data["duration_seconds"], 48.0833)

    @patch("untraced_2d_engine.reference_analyzer.subprocess.run")
    def test_scene_detector_parses_showinfo_timestamps(self, run):
        run.return_value = MagicMock(returncode=0, stderr="[Parsed_showinfo] n:0 pts_time:1.250\n[Parsed_showinfo] n:1 pts_time:4.500\n")
        with tempfile.TemporaryDirectory() as directory:
            video = Path(directory) / "ref.mp4"
            video.touch()
            self.assertEqual(_detect_cut_times(video, "ffmpeg", 0.3), [1.25, 4.5])

    def test_analyzer_rejects_missing_file(self):
        with self.assertRaises(ReferenceAnalysisError):
            analyze_reference_video("/path/that/does/not/exist.mp4")

    def test_analyzer_rejects_bad_threshold(self):
        with tempfile.TemporaryDirectory() as directory:
            video = Path(directory) / "ref.mp4"
            video.touch()
            with self.assertRaises(ValueError):
                analyze_reference_video(video, threshold=1.0)


if __name__ == "__main__":
    unittest.main()
