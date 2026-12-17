import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from PIL import Image

from untraced_2d_engine.video_analysis.pose_estimation import (
    PoseExtractionError, extract_pose_sequence,
)


class FakeDetector:
    def process(self, _rgb):
        points = [SimpleNamespace(x=0.5, y=0.5, visibility=0.99) for _ in range(33)]
        return SimpleNamespace(pose_landmarks=SimpleNamespace(landmark=points))


class MissingDetector:
    def process(self, _rgb):
        return SimpleNamespace(pose_landmarks=None)


class PoseExtractionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.frames = []
        for index in range(2):
            path = Path(self.temp.name) / f"frame{index}.png"
            Image.new("RGB", (32, 32), "white").save(path)
            self.frames.append(path)

    def tearDown(self):
        self.temp.cleanup()

    def test_extracts_named_timestamped_full_body_landmarks(self):
        result = extract_pose_sequence(self.frames, [0.0, 0.5], pose_detector=FakeDetector())
        self.assertEqual([frame["time"] for frame in result], [0.0, 0.5])
        self.assertEqual(set(result[0]["landmarks"]), {
            "left_shoulder", "right_shoulder", "left_elbow", "right_elbow",
            "left_wrist", "right_wrist", "left_hip", "right_hip",
            "left_knee", "right_knee", "left_ankle", "right_ankle",
        })

    def test_fails_closed_when_pose_is_missing(self):
        with self.assertRaisesRegex(PoseExtractionError, "no detected"):
            extract_pose_sequence(self.frames, [0.0, 0.5], pose_detector=MissingDetector())

    def test_rejects_bad_timestamps(self):
        with self.assertRaisesRegex(PoseExtractionError, "strictly increasing"):
            extract_pose_sequence(self.frames, [0.5, 0.5], pose_detector=FakeDetector())


if __name__ == "__main__":
    unittest.main()
