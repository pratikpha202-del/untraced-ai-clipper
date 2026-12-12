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


    def test_encode_video_uses_bounded_ffmpeg_environment(self):
        import os
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            frames = root / "frames"
            frames.mkdir()
            output = root / "final.mp4"

            def fake_ffmpeg(command, **kwargs):
                output.write_bytes(b"mp4")
                return None

            with patch.dict("os.environ", {"UNTRACED_HUGE_PROJECT_PAYLOAD": "x" * 200000}):
                with patch("untraced_2d_engine.engine.subprocess.run", side_effect=fake_ffmpeg) as run:
                    encode_video(frames, output)
            child_env = run.call_args.kwargs["env"]
            self.assertNotIn("UNTRACED_HUGE_PROJECT_PAYLOAD", child_env)
            self.assertEqual(child_env.get("PATH"), os.environ.get("PATH"))
            self.assertLess(sum(len(k) + len(v) + 2 for k, v in child_env.items()), 32768)

    def test_encode_video_rejects_missing_audio_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            frames = root / "frames"
            frames.mkdir()
            with self.assertRaises(EngineError):
                encode_video(frames, root / "out.mp4", narration=root / "missing.wav")



    def test_encode_video_synthesizes_local_bgm_and_ducks_under_narration(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            frames = root / "frames"
            frames.mkdir()
            (frames / "frame_000001.png").write_bytes(b"frame")
            (frames / "frame_000002.png").write_bytes(b"frame")
            voice = root / "voice.wav"
            voice.write_bytes(b"audio")
            output = root / "final.mp4"
            generated = {}

            def fake_bgm(path, duration, mood, *, ffmpeg):
                generated.update(path=path, duration=duration, mood=mood, ffmpeg=ffmpeg)
                Path(path).write_bytes(b"RIFF" + b"0" * 64)
                return path

            def fake_ffmpeg(command, **kwargs):
                output.write_bytes(b"mp4")
                return None

            with patch("untraced_2d_engine.engine.generate_procedural_bgm", side_effect=fake_bgm):
                with patch("untraced_2d_engine.engine.subprocess.run", side_effect=fake_ffmpeg) as run:
                    result = encode_video(
                        frames, output, fps=2, narration=voice,
                        procedural_bgm_mood="dark_mystery",
                    )

            self.assertEqual(result, str(output))
            self.assertEqual(generated["duration"], 1.0)
            self.assertEqual(generated["mood"], "dark_mystery")
            command = run.call_args.args[0]
            graph = command[command.index("-filter_complex") + 1]
            self.assertIn("sidechaincompress", graph)
            self.assertIn("[voice]asplit=2[voice_sc][voice_mix]", graph)
            self.assertIn("[voice_mix][ducked_music]amix", graph)
            self.assertFalse(Path(generated["path"]).exists())

    def test_encode_video_rejects_explicit_and_procedural_music_together(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            frames = root / "frames"
            frames.mkdir()
            voice = root / "voice.wav"
            music = root / "music.wav"
            voice.write_bytes(b"audio")
            music.write_bytes(b"audio")
            with patch("untraced_2d_engine.engine.subprocess.run") as run:
                with self.assertRaisesRegex(EngineError, "either background_music or procedural_bgm_mood"):
                    encode_video(
                        frames, root / "out.mp4", narration=voice,
                        background_music=music, procedural_bgm_mood="dark_mystery",
                    )
                run.assert_not_called()

if __name__ == "__main__":
    unittest.main()
