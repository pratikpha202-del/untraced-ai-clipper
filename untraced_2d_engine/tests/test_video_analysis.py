import unittest

from untraced_2d_engine.video_analysis.extract import (
    VideoAnalysisError,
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


if __name__ == "__main__":
    unittest.main()
