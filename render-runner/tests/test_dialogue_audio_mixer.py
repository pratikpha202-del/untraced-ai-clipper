"""Regression tests for bounded-argv dialogue timeline mixing."""
import tempfile
import unittest
import wave
from array import array
from pathlib import Path
from unittest.mock import patch

from services.dialogue_audio import DialogueAudioPipeline


def write_clip(path: Path, value: int, frames: int = 2400) -> None:
    samples = array("h", [value]) * frames
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(24000)
        audio.writeframes(samples.tobytes())


class DialogueTimelineMixerTests(unittest.TestCase):
    def test_mixes_many_dialogue_lines_without_a_giant_ffmpeg_argv(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "timeline.wav"
            calls = []

            def synthesizer(text, language, voice, path):
                calls.append(text)
                write_clip(path, 10000)

            dialogue = [
                {"character_id": "CHAR_01", "language": "mr", "text": f"line {i}",
                 "start_seconds": i * 0.01}
                for i in range(120)
            ]
            with patch("services.dialogue_audio.shutil.which", return_value="/usr/bin/ffmpeg"):
                result = DialogueAudioPipeline(synthesizer).render(
                    dialogue,
                    voice_profiles={"CHAR_01": "satvik"},
                    output_file=output,
                    duration_seconds=2.0,
                )

            self.assertEqual(len(calls), 120)
            self.assertEqual(result["line_count"], 120)
            with wave.open(str(output), "rb") as audio:
                self.assertEqual(audio.getnframes(), 48000)
                samples = array("h")
                samples.frombytes(audio.readframes(audio.getnframes()))
            self.assertEqual(samples[0], 10000)
            self.assertGreater(samples[1200], 10000)
            self.assertLessEqual(max(samples), 32767)


if __name__ == "__main__":
    unittest.main()
