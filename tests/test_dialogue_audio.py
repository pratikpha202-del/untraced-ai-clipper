"""Tests for the model-agnostic dialogue audio timeline pipeline."""
from __future__ import annotations

import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from services.dialogue_audio import DialogueAudioError, DialogueAudioPipeline


def _write_wav(path: Path, value: int = 1000) -> None:
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(24000)
        audio.writeframes((value.to_bytes(2, "little", signed=True)) * 240)


def _write_wav_seconds(path: Path, seconds: float, value: int = 1000) -> None:
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(24000)
        audio.writeframes((value.to_bytes(2, "little", signed=True)) * int(24000 * seconds))


class DialogueAudioPipelineTests(unittest.TestCase):
    def test_synthesizes_each_character_line_and_mixes_timeline(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            calls = []

            def synthesize(text, language, voice_id, output_path):
                calls.append((text, language, voice_id))
                _write_wav(output_path, 1000 if voice_id == "male_mr" else 2000)

            output = root / "dialogue.wav"

            with patch("services.dialogue_audio.shutil.which", return_value="/usr/bin/ffmpeg"):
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
            with wave.open(str(output), "rb") as mixed:
                self.assertEqual(mixed.getnframes(), 4 * 24000)
                samples = mixed.readframes(mixed.getnframes())
            self.assertEqual(int.from_bytes(samples[12000 * 2:12000 * 2 + 2], "little", signed=True), 1000)
            self.assertEqual(int.from_bytes(samples[42000 * 2:42000 * 2 + 2], "little", signed=True), 2000)

    def test_measured_tts_durations_shift_overlapping_lines_and_extend_audio(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            def synthesize(text, language, voice_id, output_path):
                _write_wav_seconds(output_path, 1.0 if voice_id == "first" else 0.5)
            with patch("services.dialogue_audio.shutil.which", return_value="/usr/bin/ffmpeg"):
                result = DialogueAudioPipeline(synthesize).render(
                    [
                        {"character_id": "a", "language": "mr", "text": "पहिली ओळ", "start_seconds": 0.5},
                        {"character_id": "b", "language": "mr", "text": "दुसरी ओळ", "start_seconds": 0.8},
                    ],
                    voice_profiles={"a": "first", "b": "second"},
                    output_file=root / "dialogue.wav",
                    duration_seconds=1.0,
                )
            first, second = result["segments"]
            self.assertAlmostEqual(first["end_seconds"], 1.5, places=2)
            self.assertGreaterEqual(second["start_seconds"], first["end_seconds"] + 0.29)
            self.assertAlmostEqual(second["end_seconds"], 2.3, places=2)
            self.assertGreaterEqual(result["duration_seconds"], second["end_seconds"])
            with wave.open(str(root / "dialogue.wav"), "rb") as mixed:
                self.assertAlmostEqual(mixed.getnframes() / mixed.getframerate(), result["duration_seconds"], places=2)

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
