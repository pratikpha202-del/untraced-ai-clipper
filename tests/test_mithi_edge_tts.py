"""Tests for the local Mithi v1 Edge TTS adapter."""
from __future__ import annotations

import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from services.dialogue_audio import DialogueAudioError
from services.mithi_edge_tts import MithiEdgeSynthesizer, download_mithi_edge


def write_wav(path: Path, *, rate: int = 24000, channels: int = 1) -> None:
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(channels)
        audio.setsampwidth(2)
        audio.setframerate(rate)
        audio.writeframes(b"\x00\x00" * 240)


class MithiEdgeAdapterTests(unittest.TestCase):
    def make_model(self, root: Path) -> Path:
        model = root / "mithi-v1-edge"
        model.mkdir()
        (model / "run.py").write_text("# model CLI placeholder", encoding="utf-8")
        return model

    def test_invokes_local_cli_and_validates_24khz_mono_output(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            model = self.make_model(root)
            output = root / "speech.wav"

            def fake_run(command, **kwargs):
                write_wav(output)
                return None

            backend = MithiEdgeSynthesizer(model, device="cpu", threads=2)
            with patch("services.mithi_edge_tts.subprocess.run", side_effect=fake_run) as run:
                result = backend("नमस्कार! [pause] (laughs)", "mr", "satvik", output)

            args = run.call_args.args[0]
            self.assertIn("--lang", args)
            self.assertEqual(args[args.index("--text") + 1], "नमस्कार!")
            self.assertEqual(args[args.index("--lang") + 1], "mr")
            self.assertEqual(args[args.index("--voice") + 1], "satvik")
            self.assertEqual(kwargs_value(run.call_args.kwargs, "cwd"), str(model.resolve()))
            self.assertEqual(result["sample_rate"], 24000)
            self.assertEqual(result["channels"], 1)
            self.assertEqual(result["model"], "Oomni/mithi-v1-edge")

    def test_rejects_unknown_language_and_voice_without_running_model(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            backend = MithiEdgeSynthesizer(self.make_model(root))
            with patch("services.mithi_edge_tts.subprocess.run") as run:
                with self.assertRaisesRegex(DialogueAudioError, "language"):
                    backend("Hello", "xx", "satvik", root / "out.wav")
                with self.assertRaisesRegex(DialogueAudioError, "voice"):
                    backend("Hello", "en", "unknown", root / "out.wav")
            run.assert_not_called()

    def test_rejects_wrong_wav_format(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            backend = MithiEdgeSynthesizer(self.make_model(root))

            def fake_run(command, **kwargs):
                write_wav(Path(command[command.index("--out") + 1]), rate=16000)

            with patch("services.mithi_edge_tts.subprocess.run", side_effect=fake_run):
                with self.assertRaisesRegex(DialogueAudioError, "24 kHz mono"):
                    backend("नमस्कार", "mr", "charvi", root / "bad.wav")

    def test_requires_model_directory(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaisesRegex(DialogueAudioError, "run.py"):
                MithiEdgeSynthesizer(Path(temp) / "missing")

    def test_download_is_explicit_and_checks_cli(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "model"
            with patch("services.mithi_edge_tts.shutil.which", return_value=None):
                with self.assertRaisesRegex(DialogueAudioError, "Hugging Face CLI"):
                    download_mithi_edge(target)


def kwargs_value(kwargs, key):
    return kwargs[key]


if __name__ == "__main__":
    unittest.main()
