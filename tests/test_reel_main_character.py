import unittest

from services.reel_main_character import SpeakerCandidate, select_main_speaker


def track(track_id, motion, count=12, center=0.5):
    return SpeakerCandidate(track_id, tuple({
        "t": i * 0.25,
        "mouth_motion": motion,
        "bbox": [center - 0.12, 0.2, center + 0.12, 0.8],
    } for i in range(count)))


class MainSpeakerSelectionTests(unittest.TestCase):
    def test_selects_face_with_strong_mouth_motion_during_speech(self):
        decision = select_main_speaker(
            [track("listener", 0.05), track("speaker", 0.95)],
            [(0.0, 3.0)],
        )
        self.assertEqual(decision.selected_track_id, "speaker")
        self.assertFalse(decision.ambiguous)

    def test_refuses_ambiguous_two_speakers(self):
        decision = select_main_speaker(
            [track("a", 0.8), track("b", 0.78)],
            [(0.0, 3.0)],
        )
        self.assertIsNone(decision.selected_track_id)
        self.assertTrue(decision.ambiguous)

    def test_no_speech_means_no_automatic_replacement(self):
        decision = select_main_speaker([track("a", 0.9)], [])
        self.assertIsNone(decision.selected_track_id)
        self.assertTrue(decision.ambiguous)


if __name__ == "__main__":
    unittest.main()
