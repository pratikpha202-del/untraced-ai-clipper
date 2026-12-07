import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from untraced_2d_engine.procedural_audio import (
    ProceduralAudioError,
    generate_procedural_bgm,
)


class ProceduralBgmTests(unittest.TestCase):
    def test_builds_local_ffmpeg_synth_command_for_dark_mystery(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "score.wav"

            def fake_ffmpeg(command, **kwargs):
                output.write_bytes(b"RIFF" + b"\0" * 64)
                return None

            with patch("untraced_2d_engine.procedural_audio.subprocess.run", side_effect=fake_ffmpeg) as run:
                result = generate_procedural_bgm(output, 42, "dark_mystery")

            self.assertEqual(result, str(output.resolve()))
            command = run.call_args.args[0]
            self.assertEqual(command.count("-f"), 4)
            self.assertTrue(any(arg.startswith("sine=frequency=65.41:") for arg in command if isinstance(arg, str)))
            graph = command[command.index("-filter_complex") + 1]
            self.assertIn("amix=inputs=4:normalize=0", graph)
            self.assertIn("afade=t=in", graph)
            self.assertIn("afade=t=out", graph)
            self.assertIn("pcm_s16le", command)

    def test_rejects_invalid_duration_and_mood_without_running_ffmpeg(self):
        with patch("untraced_2d_engine.procedural_audio.subprocess.run") as run:
            with self.assertRaises(ProceduralAudioError):
                generate_procedural_bgm("/tmp/score.wav", 0)
            with self.assertRaises(ProceduralAudioError):
                generate_procedural_bgm("/tmp/score.wav", 5, "unlimited_free")
            run.assert_not_called()

    def test_reports_empty_output(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "empty.wav"
            with patch("untraced_2d_engine.procedural_audio.subprocess.run"):
                with self.assertRaisesRegex(ProceduralAudioError, "valid procedural BGM"):
                    generate_procedural_bgm(output, 5)


if __name__ == "__main__":
    unittest.main()
