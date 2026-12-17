import unittest

from services.reel_active_speaker import (
    associate_face_observations,
    speech_intervals_from_transcript,
)


class ActiveSpeakerHelpersTests(unittest.TestCase):
    def test_whisper_segments_become_speech_intervals(self):
        intervals = speech_intervals_from_transcript([
            {"start": 0.2, "end": 1.1, "text": "hello"},
            {"start": 1.4, "end": 2.0, "text": ""},
            {"start": 2.1, "end": 1.9, "text": "invalid"},
        ])
        self.assertEqual(intervals, [(0.2, 1.1)])

    def test_adjacent_face_observations_keep_track_identity(self):
        candidates = associate_face_observations([
            {"t": 0.0, "cx": 0.4, "cy": 0.4, "mouth_open": 0.1, "bbox": [0.3, 0.2, 0.5, 0.6]},
            {"t": 0.125, "cx": 0.41, "cy": 0.4, "mouth_open": 0.3, "bbox": [0.31, 0.2, 0.51, 0.6]},
        ])
        self.assertEqual(len(candidates), 1)
        self.assertEqual(len(candidates[0].observations), 2)
        self.assertGreater(candidates[0].observations[1]["mouth_motion"], 0)

    def test_distant_faces_receive_separate_tracks(self):
        candidates = associate_face_observations([
            {"t": 0.0, "cx": 0.2, "cy": 0.4, "mouth_open": 0.1, "bbox": [0.1, 0.2, 0.3, 0.6]},
            {"t": 0.125, "cx": 0.8, "cy": 0.4, "mouth_open": 0.1, "bbox": [0.7, 0.2, 0.9, 0.6]},
        ])
        self.assertEqual(len(candidates), 2)

    def test_scene_cut_starts_a_new_identity_track(self):
        candidates = associate_face_observations([
            {"t": 0.0, "cx": 0.4, "cy": 0.4, "mouth_open": 0.1, "bbox": [0.3, 0.2, 0.5, 0.6], "shot_id": "shot-0"},
            {"t": 0.125, "cx": 0.4, "cy": 0.4, "mouth_open": 0.3, "bbox": [0.3, 0.2, 0.5, 0.6], "shot_id": "shot-1"},
        ])
        self.assertEqual(len(candidates), 2)

    def test_ambiguous_nearest_track_does_not_guess_identity(self):
        candidates = associate_face_observations([
            {"t": 0.0, "cx": 0.4, "cy": 0.4, "mouth_open": 0.1, "bbox": [0.3, 0.2, 0.5, 0.6]},
            {"t": 0.0, "cx": 0.6, "cy": 0.4, "mouth_open": 0.1, "bbox": [0.5, 0.2, 0.7, 0.6]},
            {"t": 0.125, "cx": 0.5, "cy": 0.4, "mouth_open": 0.3, "bbox": [0.4, 0.2, 0.6, 0.6]},
        ])
        self.assertEqual(len(candidates), 3)

    def test_long_gap_starts_a_new_track(self):
        candidates = associate_face_observations([
            {"t": 0.0, "cx": 0.4, "cy": 0.4, "mouth_open": 0.1, "bbox": [0.3, 0.2, 0.5, 0.6]},
            {"t": 1.0, "cx": 0.4, "cy": 0.4, "mouth_open": 0.3, "bbox": [0.3, 0.2, 0.5, 0.6]},
        ])
        self.assertEqual(len(candidates), 2)

    def test_invalid_tracking_distance_is_rejected(self):
        with self.assertRaises(ValueError):
            associate_face_observations([], max_center_distance=0)

    def test_invalid_tracking_time_gap_is_rejected(self):
        with self.assertRaises(ValueError):
            associate_face_observations([], max_time_gap=0)


if __name__ == "__main__":
    unittest.main()
