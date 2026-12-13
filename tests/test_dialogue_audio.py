"""Tests for the model-agnostic dialogue audio timeline pipeline."""
from __future__ import annotations

import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from services.dialogue_audio import DialogueAudioError, DialogueAudioPipeline


def _write_wav(path: Path) -> None:
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(24000)
        audio.writeframes(b"\x00\x00" * 240)


class DialogueAudioPipelineTests(unittest.TestCase):
    def test_synthesizes_each_character_line_and_mixes_timeline(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            calls = []

            def synthesize(text, language, voice_id, output_path):
                calls.append((text, language, voice_id))
                _write_wav(output_path)

            output = root / "dialogue.wav"

            captured_filter = []

            def fake_ffmpeg(command, **kwargs):
                script_path = Path(command[command.index("-filter_complex_script") + 1])
                captured_filter.append(script_path.read_text(encoding="utf-8"))
                Path(command[-1]).write_bytes(b"RIFF" + b"\x00" * 80)
                return None

            with patch("services.dialogue_audio.shutil.which", return_value="/usr/bin/ffmpeg"), patch(
                "services.dialogue_audio.subprocess.run", side_effect=fake_ffmpeg
            ) as run:
                result = DialogueAudioPipeline(synthesize).render(
                    [
                        {"character_id": "pratu", "language": "mr", "text": "कसा आहेस?", "start_seconds": 0.5},
                        {"character_id": "rutuja", "language": "hi", "text": "मैं ठीक हूँ।", "start_seconds": 1.75},
                    ],
                    voice_profiles={
                        "pratu": {"mr": "male_mr", "default": "male"},
                        "rutuja": {"hi": "female_hi"},
                    },
                    output_file=output,
                    duration_seconds=4,
                )

            self.assertEqual(result["status"], "dialogue_audio_rendered")
            self.assertEqual(result["line_count"], 2)
            self.assertEqual(result["segments"][0]["text"], "कसा आहेस?")
            self.assertEqual([call[2] for call in calls], ["male_mr", "female_hi"])
            self.assertTrue(output.is_file())
            command = run.call_args.args[0]
            self.assertIn("-filter_complex_script", command)
            self.assertNotIn("-filter_complex", command)
            self.assertEqual(len(captured_filter), 1)
            self.assertIn("adelay=500:all=1", captured_filter[0])
            self.assertIn("adelay=1750:all=1", captured_filter[0])

    def test_missing_voice_profile_fails_before_synthesis(self):
        called = False

        def synthesize(*args):
            nonlocal called
            called = True

        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaisesRegex(DialogueAudioError, "no voice profile"):
                DialogueAudioPipeline(synthesize).render(
                    [{"character_id": "unknown", "language": "mr", "text": "नमस्कार"}],
                    voice_profiles={},
                    output_file=Path(temp) / "dialogue.wav",
                    duration_seconds=4,
                )
        self.assertFalse(called)

    def test_rejects_dialogue_outside_episode(self):
        def synthesize(*args):
            raise AssertionError("must not synthesize")

        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaisesRegex(DialogueAudioError, "outside"):
                DialogueAudioPipeline(synthesize).render(
                    [{"character_id": "pratu", "language": "mr", "text": "नमस्कार", "start_seconds": 4}],
                    voice_profiles={"pratu": "male"},
                    output_file=Path(temp) / "dialogue.wav",
                    duration_seconds=4,
                )

    def test_requires_ffmpeg_before_generating_clips(self):
        called = False

        def synthesize(*args):
            nonlocal called
            called = True

        with tempfile.TemporaryDirectory() as temp:
            with patch("services.dialogue_audio.shutil.which", return_value=None):
                with self.assertRaisesRegex(DialogueAudioError, "ffmpeg"):
                    DialogueAudioPipeline(synthesize).render(
                        [{"character_id": "pratu", "language": "mr", "text": "नमस्कार"}],
                        voice_profiles={"pratu": "male"},
                        output_file=Path(temp) / "dialogue.wav",
                        duration_seconds=4,
                    )
        self.assertFalse(called)


if __name__ == "__main__":
    unittest.main()
