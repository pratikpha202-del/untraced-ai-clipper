import unittest

from services.scene_timing import allocate_scene_durations


class SceneTimingTests(unittest.TestCase):
    def test_word_timestamps_drive_scene_durations_and_cover_audio(self):
        script = "The first scene begins now. The second scene starts after this."
        words = [
            {"text": token, "start": index * 0.5, "end": index * 0.5 + 0.4}
            for index, token in enumerate(script.replace(".", "").split())
        ]
        durations = allocate_scene_durations(
            script, words, 2, 5.0,
            scene_beats=["The first scene begins now.", "The second scene starts after this."],
        )
        self.assertEqual(len(durations), 2)
        self.assertAlmostEqual(sum(durations), 5.0, places=3)
        self.assertGreater(durations[1], 0)

    def test_scene_beats_must_match_script_in_order(self):
        script = "The first scene. The second scene."
        words = [
            {"text": token, "start": index * 0.4, "end": index * 0.4 + 0.3}
            for index, token in enumerate(script.replace(".", "").split())
        ]
        with self.assertRaisesRegex(ValueError, "do not exactly cover"):
            allocate_scene_durations(
                script, words, 2, 3.0,
                scene_beats=["The second scene.", "The first scene."],
            )

    def test_rejects_script_audio_mismatch(self):
        with self.assertRaisesRegex(ValueError, "matched only"):
            allocate_scene_durations(
                "This script is completely different from the audio.",
                [{"text": "unrelated spoken words", "start": 0.0, "end": 1.0}],
                2,
                1.0,
            )

    def test_rejects_more_images_than_script_words(self):
        with self.assertRaisesRegex(ValueError, "number of script words"):
            allocate_scene_durations(
                "Only two words", [
                    {"text": "Only", "start": 0.0, "end": 0.4},
                    {"text": "two", "start": 0.5, "end": 0.8},
                    {"text": "words", "start": 0.9, "end": 1.2},
                ], 4, 1.5,
            )


if __name__ == "__main__":
    unittest.main()
