from __future__ import annotations

import tempfile
import unittest
import sys
import wave
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "render-runner"))
from zonos3_narration import Zonos3CpuNarrator, Zonos3TtsError, render_owner_narration


def write_wav(path: Path, *, rate: int = 44100, channels: int = 1, width: int = 2) -> None:
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(channels)
        audio.setsampwidth(width)
        audio.setframerate(rate)
        audio.writeframes(b"\x00" * rate * channels * width)


class Zonos3NarrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.cli = self.root / "zonos3-cli"
        self.cli.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        self.cli.chmod(0o755)
        self.backbone = self.root / "backbone-ptq.gguf"
        self.backbone.write_bytes(b"gguf")
        self.reference = self.root / "reference.wav"
        write_wav(self.reference)

    def tearDown(self):
        self.temp.cleanup()

    def test_uses_private_reference_on_cpu_and_validates_audio_and_embedding(self):
        output = self.root / "narration.wav"
        cache = self.root / "cache"

        def fake_run(command, **kwargs):
            write_wav(Path(command[4]))
            embedding = Path(command[command.index("--save-speaker-embedding") + 1])
            embedding.parent.mkdir(parents=True, exist_ok=True)
            embedding.write_bytes(b"speaker-embedding" * 8)
            return type("Completed", (), {"stdout": "ok", "stderr": ""})()

        narrator = Zonos3CpuNarrator(
            cli_path=self.cli,
            backbone_path=self.backbone,
            reference_audio=self.reference,
            cache_dir=cache,
        )
        with patch("zonos3_narration.subprocess.run", side_effect=fake_run) as run:
            result = narrator.synthesize("नमस्कार मित्रांनो", "mr", output)

        command = run.call_args.args[0]
        self.assertIn("--cpu", command)
        self.assertIn("--clone", command)
        self.assertLessEqual(len(command[command.index("--tts") + 1]), 1200)
        self.assertEqual(command[command.index("--clone") + 1], str(self.reference.resolve()))
        self.assertEqual(result["provider"], "ZONOS3-Mini GGML CPU")
        self.assertEqual(result["sample_rate"], 44100)
        self.assertEqual(result["channels"], 1)
        self.assertGreater(result["duration_seconds"], 0)
        self.assertTrue(Path(result["speaker_embedding"]).is_file())

    def test_long_narration_is_chunked_and_merged_without_large_cli_argument(self):
        output = self.root / "long-narration.wav"
        narrator = Zonos3CpuNarrator(
            cli_path=self.cli,
            backbone_path=self.backbone,
            reference_audio=self.reference,
            cache_dir=self.root / "long-cache",
        )
        calls = []

        def fake_run(command, **kwargs):
            chunk = command[command.index("--tts") + 1]
            self.assertLessEqual(len(chunk), 1200)
            calls.append(chunk)
            write_wav(Path(command[4]))
            embedding = Path(command[command.index("--save-speaker-embedding") + 1])
            embedding.parent.mkdir(parents=True, exist_ok=True)
            embedding.write_bytes(b"speaker-embedding" * 8)
            return type("Completed", (), {"stdout": "ok", "stderr": ""})()

        long_text = " ".join(["हा मोठा narration मजकूर आहे."] * 180)
        with patch("zonos3_narration.subprocess.run", side_effect=fake_run):
            result = narrator.synthesize(long_text, "mr", output)

        self.assertGreater(len(calls), 1)
        self.assertEqual(" ".join(calls).split(), long_text.split())
        self.assertEqual(result["status"], "ready")
        self.assertTrue(output.is_file())
        self.assertEqual(list((self.root / "long-cache").glob("owner-narration-part-*.wav")), [])

    def test_rejects_unsupported_language_before_model_call(self):
        narrator = Zonos3CpuNarrator(
            cli_path=self.cli,
            backbone_path=self.backbone,
            reference_audio=self.reference,
            cache_dir=self.root / "cache",
        )
        with patch("zonos3_narration.subprocess.run") as run:
            with self.assertRaisesRegex(Zonos3TtsError, "language"):
                narrator.synthesize("Hello", "xx", self.root / "out.wav")
        run.assert_not_called()

    def test_rejects_missing_cli_and_reference(self):
        with self.assertRaisesRegex(Zonos3TtsError, "CLI is missing"):
            Zonos3CpuNarrator(
                cli_path=self.root / "missing",
                backbone_path=self.backbone,
                reference_audio=self.reference,
                cache_dir=self.root / "cache",
            )
        with self.assertRaisesRegex(Zonos3TtsError, "reference WAV"):
            Zonos3CpuNarrator(
                cli_path=self.cli,
                backbone_path=self.backbone,
                reference_audio=self.root / "missing.wav",
                cache_dir=self.root / "cache",
            )

    def test_render_owner_narration_recovers_text_from_approved_scene_beats(self):
        captured = {}

        class FakeNarrator:
            def __init__(self, **kwargs):
                captured["init"] = kwargs

            def synthesize(self, text, language, output):
                captured["text"] = text
                captured["language"] = language
                captured["output"] = output
                return {"status": "ready"}

        project = {
            "script": {"language": "hi"},
            "production": {"scenes": [
                {"narration_beat": "पहला रहस्य।", "dialogues": [{"text": "अलग संवाद"}]},
                {"narration_beat": "दूसरा रहस्य।"},
                {"narration_beat": ""},
            ]},
        }
        with patch("zonos3_narration.Zonos3CpuNarrator", FakeNarrator):
            result = render_owner_narration(
                project,
                cli_path=self.cli,
                backbone_path=self.backbone,
                reference_audio=self.reference,
                output_file=self.root / "out.wav",
                cache_dir=self.root / "cache",
            )
        self.assertEqual(result["status"], "ready")
        self.assertEqual(captured["text"], "पहला रहस्य।\\n\\nदूसरा रहस्य।")
        self.assertEqual(captured["language"], "hi")

    def test_render_owner_narration_fails_clearly_when_no_approved_text_exists(self):
        with self.assertRaisesRegex(Zonos3TtsError, "scene narration beats"):
            render_owner_narration(
                {"files": {}, "production": {"scenes": []}},
                cli_path=self.cli,
                backbone_path=self.backbone,
                reference_audio=self.reference,
                output_file=self.root / "out.wav",
                cache_dir=self.root / "cache",
            )


if __name__ == "__main__":
    unittest.main()
