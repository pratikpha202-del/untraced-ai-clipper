import unittest
from types import SimpleNamespace

from services.reel_pose_estimation import pose_landmarks_to_dict


class ReelPoseEstimationTests(unittest.TestCase):
    def test_converts_media_pipe_shoulder_and_hip_landmarks(self):
        points = [SimpleNamespace(x=0.0, y=0.0, visibility=0.0) for _ in range(25)]
        points[11] = SimpleNamespace(x=0.4, y=0.3, visibility=0.9)
        points[12] = SimpleNamespace(x=0.6, y=0.3, visibility=0.8)
        points[23] = SimpleNamespace(x=0.43, y=0.6, visibility=0.9)
        points[24] = SimpleNamespace(x=0.57, y=0.6, visibility=0.8)
        result = pose_landmarks_to_dict(points)
        self.assertEqual(result["left_shoulder"], [0.4, 0.3, 0.9])
        self.assertEqual(result["right_hip"], [0.57, 0.6, 0.8])

    def test_missing_landmark_returns_empty_pose(self):
        self.assertEqual(pose_landmarks_to_dict([]), {})


if __name__ == "__main__":
    unittest.main()
