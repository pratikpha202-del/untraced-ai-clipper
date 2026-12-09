import unittest

from untraced_2d_engine.engine import _prepare_scene_timing
from untraced_2d_engine.lipsync import phonemes_to_rig_state_timeline, phonemes_to_viseme_timeline


class PhonemeVisemeTimelineTests(unittest.TestCase):
    def test_arpabet_events_compile_to_visemes_and_silence(self):
        timeline = phonemes_to_viseme_timeline(
            [
                {"start": 0.10, "end": 0.22, "phoneme": "M"},
                {"start": 0.22, "end": 0.36, "phoneme": "AE"},
                {"start": 0.50, "end": 0.65, "phoneme": "F"},
            ],
            duration_seconds=1.0,
        )
        self.assertEqual(
            timeline,
            [
                {"time": 0.0, "state": "sil"},
                {"time": 0.1, "state": "PP"},
                {"time": 0.22, "state": "E"},
                {"time": 0.36, "state": "sil"},
                {"time": 0.5, "state": "FF"},
                {"time": 0.65, "state": "sil"},
            ],
        )

    def test_custom_phoneme_map_and_silence_state(self):
        timeline = phonemes_to_viseme_timeline(
            [{"start": 0, "end": 0.2, "phoneme": "AA"}],
            duration_seconds=1,
            phoneme_map={"AA": "mouth_open"},
            silence_state="mouth_closed",
        )
        self.assertEqual(timeline[0]["state"], "mouth_open")
        self.assertEqual(timeline[1], {"time": 0.2, "state": "mouth_closed"})

    def test_unknown_phoneme_and_overlapping_intervals_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "unmapped"):
            phonemes_to_viseme_timeline(
                [{"start": 0, "end": 0.2, "phoneme": "UNKNOWN"}],
                duration_seconds=1,
            )
        with self.assertRaisesRegex(ValueError, "must not overlap"):
            phonemes_to_viseme_timeline(
                [
                    {"start": 0, "end": 0.3, "phoneme": "M"},
                    {"start": 0.2, "end": 0.4, "phoneme": "AA"},
                ],
                duration_seconds=1,
            )

    def test_phoneme_visemes_are_attached_to_the_selected_character_rig_part(self):
        scenes = [{
            "duration": 1.0,
            "sprites": [
                {"character_id": "pratu"},
                {"character_id": "rutuja"},
            ],
        }]
        timeline = phonemes_to_viseme_timeline(
            [{"start": 0.1, "end": 0.3, "phoneme": "M"}],
            duration_seconds=1,
        )
        _prepare_scene_timing(
            scenes, "cut", 0, 24,
            mouth_timeline=timeline,
            part_id="mouth",
            character_id="pratu",
        )
        self.assertEqual(scenes[0]["sprites"][0]["part_states"]["mouth"], timeline)
        self.assertNotIn("part_states", scenes[0]["sprites"][1])


    def test_phonemes_collapse_to_states_available_in_reference_rig(self):
        timeline = phonemes_to_rig_state_timeline(
            [
                {"start": 0.0, "end": 0.1, "phoneme": "M"},
                {"start": 0.1, "end": 0.2, "phoneme": "T"},
                {"start": 0.2, "end": 0.4, "phoneme": "AA"},
            ],
            duration_seconds=0.5,
            available_states=["closed", "half", "open"],
        )
        self.assertEqual(
            timeline,
            [
                {"time": 0.0, "state": "closed"},
                {"time": 0.1, "state": "half"},
                {"time": 0.2, "state": "open"},
                {"time": 0.4, "state": "closed"},
            ],
        )

    def test_phoneme_map_cannot_reference_missing_rig_state(self):
        with self.assertRaisesRegex(ValueError, "do not exist"):
            phonemes_to_rig_state_timeline(
                [{"start": 0, "end": 0.2, "phoneme": "M"}],
                duration_seconds=1,
                available_states=["closed", "open"],
                phoneme_map={"M": "bilabial"},
            )

    def test_rig_phoneme_timeline_requires_closed_state(self):
        with self.assertRaisesRegex(ValueError, "closed/silence"):
            phonemes_to_rig_state_timeline(
                [{"start": 0, "end": 0.2, "phoneme": "M"}],
                duration_seconds=1,
                available_states=["half", "open"],
            )


if __name__ == "__main__":
    unittest.main()
