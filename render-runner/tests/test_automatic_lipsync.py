import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from services.automatic_lipsync import (
    AutomaticLipSyncError, apply_configured_phoneme_alignment,
    select_amplitude_lipsync_target,
)


class FakeAligner:
    def __init__(self, **kwargs):
        self.kwargs = kwargs

    def align(self, audio, transcript):
        return {"phoneme_events": [
            {"start": 0.1, "end": 0.2, "phoneme": "M"},
            {"start": 0.2, "end": 0.45, "phoneme": "AA"},
        ]}


def fixture_project():
    return {
        "characters": {
            "hero": {"rig": [{"id": "mouth", "states": {
                "closed": "mouth_closed.png", "half": "mouth_half.png", "open": "mouth_open.png"
            }}]}
        },
        "scenes": [{"duration_seconds": 1.0}],
    }


class AutomaticLipSyncTests(unittest.TestCase):
    def test_amplitude_target_uses_only_eligible_character_when_unambiguous(self):
        project = fixture_project()
        self.assertEqual(
            select_amplitude_lipsync_target(project),
            {"character_id": "hero", "part_id": "mouth"},
        )

    def test_amplitude_target_requires_explicit_speaker_for_multiple_characters(self):
        project = fixture_project()
        project["characters"]["friend"] = project["characters"]["hero"]
        self.assertIsNone(select_amplitude_lipsync_target(project))
        self.assertEqual(
            select_amplitude_lipsync_target(project, {"speaker_character_id": "friend"}),
            {"character_id": "friend", "part_id": "mouth"},
        )

    def test_amplitude_target_does_not_fall_back_when_requested_speaker_has_no_mouth(self):
        project = fixture_project()
        project["characters"]["friend"] = {"rig": []}
        self.assertIsNone(select_amplitude_lipsync_target(
            project, {"speaker_character_id": "friend"}
        ))

    def test_disabled_alignment_leaves_approximate_path_untouched(self):
        project = fixture_project()
        self.assertIsNone(apply_configured_phoneme_alignment(
            project, {"phoneme_alignment": {"enabled": False}}, "missing.wav"
        ))
        self.assertNotIn("audio_lipsync", project)

    def test_enabled_alignment_attaches_events_to_one_explicit_speaker(self):
        with TemporaryDirectory() as directory:
            audio = Path(directory) / "voice.wav"
            audio.write_bytes(b"wav-fixture")
            with patch("services.automatic_lipsync._audio_duration", return_value=1.0):
                project = fixture_project()
                result = apply_configured_phoneme_alignment(
                    project,
                    {"transcript": "मला आवाज ऐकू आला", "phoneme_alignment": {
                        "enabled": True, "speaker_character_id": "hero",
                        "acoustic_model": "mr.zip", "dictionary": "mr.dict",
                    }},
                    audio, aligner_factory=FakeAligner,
                )
            self.assertEqual(result["status"], "phonemes_aligned")
            self.assertEqual(project["audio_lipsync"]["character_id"], "hero")
            self.assertEqual(project["audio_lipsync"]["part_id"], "mouth")
            self.assertEqual(project["audio_lipsync"]["alignment"]["phoneme_count"], 2)

    def test_enabled_alignment_fails_closed_without_approved_transcript(self):
        with TemporaryDirectory() as directory:
            audio = Path(directory) / "voice.wav"
            audio.write_bytes(b"wav-fixture")
            with self.assertRaisesRegex(AutomaticLipSyncError, "approved voice.transcript"):
                apply_configured_phoneme_alignment(
                    fixture_project(),
                    {"phoneme_alignment": {"enabled": True, "speaker_character_id": "hero",
                     "acoustic_model": "mr.zip", "dictionary": "mr.dict"}},
                    audio, aligner_factory=FakeAligner,
                )

    def test_enabled_alignment_fails_closed_for_unknown_speaker(self):
        with TemporaryDirectory() as directory:
            audio = Path(directory) / "voice.wav"
            audio.write_bytes(b"wav-fixture")
            with patch("services.automatic_lipsync._audio_duration", return_value=1.0):
                with self.assertRaisesRegex(AutomaticLipSyncError, "no declared mouth rig"):
                    apply_configured_phoneme_alignment(
                        fixture_project(),
                        {"transcript": "hello", "phoneme_alignment": {"enabled": True,
                         "speaker_character_id": "ghost", "acoustic_model": "en.zip",
                         "dictionary": "en.dict"}},
                        audio, aligner_factory=FakeAligner,
                    )

    def test_enabled_alignment_fails_closed_for_invalid_timing(self):
        class BadAligner(FakeAligner):
            def align(self, audio, transcript):
                return {"phoneme_events": [{"start": 0.8, "end": 1.2, "phoneme": "AA"}]}
        with TemporaryDirectory() as directory:
            audio = Path(directory) / "voice.wav"
            audio.write_bytes(b"wav-fixture")
            with patch("services.automatic_lipsync._audio_duration", return_value=1.0):
                with self.assertRaisesRegex(AutomaticLipSyncError, "invalid or overlapping"):
                    apply_configured_phoneme_alignment(
                        fixture_project(),
                        {"transcript": "hello", "phoneme_alignment": {"enabled": True,
                         "speaker_character_id": "hero", "acoustic_model": "en.zip",
                         "dictionary": "en.dict"}},
                        audio, aligner_factory=BadAligner,
                    )


if __name__ == "__main__":
    unittest.main()
