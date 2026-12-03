import unittest

from services.character_voice import (
    VoiceRequestError,
    compile_character_voice_requests,
    normalize_language,
    split_text_preserving_source,
)
from services.scene_performance import PerformancePlanError


def sample():
    script = "Arya: Tu thik ahes?\nShanaya: Mala khup vait vatatay."
    return {
        "original_script": script,
        "characters": {
            "arya": {"voice_id": "ARYA_V1", "languages": ["mr", "hi", "en"]},
            "shanaya": {"voice_id": "SHANAYA_V1", "languages": ["mr", "hi", "en"]},
        },
        "scenes": [{
            "id": "scene_1", "script_start": 0, "script_end": len(script),
            "duration_seconds": 12, "character_ids": ["arya", "shanaya"],
            "beats": [
                {"start_seconds": 0, "end_seconds": 3, "speaker_id": "arya",
                 "emotion": "serious", "text": "Tu thik ahes?"},
                {"start_seconds": 4, "end_seconds": 8, "speaker_id": "shanaya",
                 "emotion": "crying", "intensity": .9, "text": "Mala khup vait vatatay."},
            ],
        }],
    }


class CharacterVoiceTests(unittest.TestCase):
    def test_language_aliases(self):
        self.assertEqual(normalize_language("Marathi"), "mr")
        self.assertEqual(normalize_language("hi-IN"), "hi")
        self.assertEqual(normalize_language("English"), "en")

    def test_unknown_language_rejected(self):
        with self.assertRaises(VoiceRequestError):
            normalize_language("Japanese")

    def test_chunking_preserves_every_character_and_whitespace(self):
        source = "First line.  \n\nSecond line with trailing space "
        chunks = split_text_preserving_source(source, max_chars=12)
        self.assertEqual("".join(item["text"] for item in chunks), source)
        self.assertEqual(chunks[0]["start"], 0)
        self.assertEqual(chunks[-1]["end"], len(source))
        for left, right in zip(chunks, chunks[1:]):
            self.assertEqual(left["end"], right["start"])

    def test_long_word_hard_splits_without_loss(self):
        source = "अ" * 37
        chunks = split_text_preserving_source(source, max_chars=8)
        self.assertEqual("".join(item["text"] for item in chunks), source)
        self.assertTrue(all(len(item["text"]) <= 8 for item in chunks))

    def test_requests_keep_character_voice_and_exact_source_offsets(self):
        project = sample()
        requests = compile_character_voice_requests(project, "scene_1", "Marathi")
        self.assertEqual([item["voice_id"] for item in requests],
                         ["ARYA_V1", "SHANAYA_V1"])
        for item in requests:
            self.assertEqual(
                project["original_script"][item["source_script_start"]:item["source_script_end"]],
                item["text"],
            )
        self.assertEqual(requests[1]["emotion"], "crying")
        self.assertEqual(requests[1]["language"], "mr")

    def test_long_dialogue_is_chunked_with_absolute_offsets(self):
        project = sample()
        text = "A" * 31
        project["original_script"] = text
        project["scenes"][0].update({"script_start": 0, "script_end": len(text)})
        project["scenes"][0]["character_ids"] = ["arya"]
        project["scenes"][0]["beats"] = [{
            "start_seconds": 0, "end_seconds": 10, "speaker_id": "arya",
            "emotion": "happy", "text": text,
        }]
        requests = compile_character_voice_requests(project, "scene_1", "en", max_chars=10)
        self.assertEqual("".join(item["text"] for item in requests), text)
        self.assertEqual(requests[0]["source_script_start"], 0)
        self.assertEqual(requests[-1]["source_script_end"], len(text))

    def test_language_must_be_configured_for_character(self):
        project = sample()
        project["characters"]["arya"]["languages"] = ["mr"]
        with self.assertRaises(VoiceRequestError):
            compile_character_voice_requests(project, "scene_1", "en")

    def test_missing_dialogue_speaker_rejected(self):
        project = sample()
        project["scenes"][0]["beats"][0]["speaker_id"] = None
        with self.assertRaises(VoiceRequestError):
            compile_character_voice_requests(project, "scene_1", "mr")


if __name__ == "__main__":
    unittest.main()
