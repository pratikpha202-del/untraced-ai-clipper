import unittest
from services.scene_performance import (
    PerformancePlanError, compile_scene_performance, validate_performance_project,
)

def sample():
    script = "Arya: Tu thik ahes?\nShanaya: Mala khup vait vatatay."
    return {
        "title": "Arya and Shanaya", "original_script": script,
        "characters": {
            "arya": {"voice_id": "ARYA_V1", "languages": ["mr", "hi", "en"]},
            "shanaya": {"voice_id": "SHANAYA_V1", "languages": ["mr", "hi", "en"]},
        },
        "scenes": [{
            "id": "scene_1", "script_start": 0, "script_end": len(script),
            "duration_seconds": 720, "environment": "college",
            "character_ids": ["arya", "shanaya"],
            "beats": [
                {"start_seconds": 0, "end_seconds": 3, "speaker_id": "arya",
                 "emotion": "serious", "text": "Tu thik ahes?"},
                {"start_seconds": 4, "end_seconds": 8, "speaker_id": "shanaya",
                 "emotion": "crying", "intensity": .9, "reaction_character_ids": ["arya"],
                 "text": "Mala khup vait vatatay."},
            ],
        }],
    }

class ScenePerformanceTests(unittest.TestCase):
    def test_preserves_full_script_and_allows_long_scenes(self):
        project = sample()
        result = validate_performance_project(project)
        self.assertEqual(result["original_script"], project["original_script"])
        self.assertEqual(result["scenes"][0]["script_text"], project["original_script"])
        self.assertEqual(result["total_duration_seconds"], 720)

    def test_emotion_compiles_voice_face_body_and_reaction(self):
        result = compile_scene_performance(sample(), "scene_1")
        crying = result["voice_cues"][1]
        self.assertEqual(crying["voice_direction"]["voice_id"], "SHANAYA_V1")
        self.assertEqual(crying["emotion"], "crying")
        self.assertEqual(result["acting_cues"][1]["facial_direction"], "tears_and_trembling_lips")
        self.assertEqual(result["acting_cues"][1]["reaction_character_ids"], ["arya"])

    def test_environment_adds_ambience(self):
        result = compile_scene_performance(sample(), "scene_1")
        self.assertIn("campus_crowd", result["ambience_layers"])
        self.assertIn("distant_bell", result["ambience_layers"])

    def test_scene_spans_cannot_skip_or_duplicate_script(self):
        project = sample()
        project["scenes"][0]["script_start"] = 1
        with self.assertRaisesRegex(PerformancePlanError, "continue exactly"):
            validate_performance_project(project)

    def test_missing_script_tail_is_rejected(self):
        project = sample()
        project["scenes"][0]["script_end"] -= 1
        with self.assertRaisesRegex(PerformancePlanError, "original script|would be omitted"):
            validate_performance_project(project)

    def test_unknown_speaker_and_emotion_are_rejected(self):
        project = sample()
        project["scenes"][0]["beats"][0]["speaker_id"] = "unknown"
        with self.assertRaisesRegex(PerformancePlanError, "unknown speaker"):
            validate_performance_project(project)
        project = sample()
        project["scenes"][0]["beats"][0]["emotion"] = "magical"
        with self.assertRaisesRegex(PerformancePlanError, "unsupported emotion"):
            validate_performance_project(project)

    def test_voice_identity_is_stable_across_languages(self):
        result = compile_scene_performance(sample(), "scene_1")
        self.assertEqual(result["preserve_character_voice_ids"],
                         {"arya": "ARYA_V1", "shanaya": "SHANAYA_V1"})

    def test_dialogue_beats_are_bound_to_exact_original_script_spans(self):
        project = sample()
        result = compile_scene_performance(project, "scene_1")
        first = result["voice_cues"][0]
        self.assertEqual(project["original_script"][first["script_start"]:first["script_end"]],
                         first["text"])
        self.assertEqual(first["script_start"], project["original_script"].index("Tu thik ahes?"))

    def test_mismatched_dialogue_text_is_rejected(self):
        project = sample()
        project["scenes"][0]["beats"][0]["text"] = "Tu kasa ahes?"
        with self.assertRaisesRegex(PerformancePlanError, "missing from or out of order"):
            validate_performance_project(project)

    def test_explicit_beat_offsets_must_match_exact_source_text(self):
        project = sample()
        beat = project["scenes"][0]["beats"][0]
        beat["script_start"] = 0
        beat["script_end"] = 13
        with self.assertRaisesRegex(PerformancePlanError, "does not match the original script"):
            validate_performance_project(project)

if __name__ == "__main__":
    unittest.main()
