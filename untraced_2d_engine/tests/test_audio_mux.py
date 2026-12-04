import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from untraced_2d_engine.engine import EngineError, encode_video


class AudioMuxTests(unittest.TestCase):
    def test_encode_video_mixes_voice_ducked_music_and_ambience(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            frames = root / "frames"
            frames.mkdir()
            voice = root / "voice.wav"
            music = root / "music.wav"
            ambience = root / "rain.wav"
            for path in (voice, music, ambience):
                path.write_bytes(b"audio")
            output = root / "final.mp4"

            def fake_ffmpeg(command, **kwargs):
                output.write_bytes(b"mp4")
                return None

            with patch("untraced_2d_engine.engine.subprocess.run", side_effect=fake_ffmpeg) as run:
                result = encode_video(
                    frames, output, narration=voice,
                    background_music=music, ambience=ambience,
                )
            self.assertEqual(result, str(output))
            command = run.call_args.args[0]
            graph = command[command.index("-filter_complex") + 1]
            self.assertIn("sidechaincompress", graph)
            self.assertIn("amix=inputs=2", graph)
            self.assertIn("volume=0.14", graph)
            self.assertIn("volume=0.08", graph)
            self.assertIn("-stream_loop", command)
            self.assertIn("[aout]", graph)

    def test_encode_video_rejects_missing_audio_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            frames = root / "frames"
            frames.mkdir()
            with self.assertRaises(EngineError):
                encode_video(frames, root / "out.mp4", narration=root / "missing.wav")


if __name__ == "__main__":
    unittest.main()
