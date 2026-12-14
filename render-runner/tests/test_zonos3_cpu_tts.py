"""Contract tests for the ZONOS3 CPU voice-cloning adapter."""
import sys, tempfile, unittest, wave
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from services.zonos3_cpu_tts import Zonos3CpuVoiceCloner
from services.dialogue_audio import DialogueAudioError

def write_wav(path: Path, seconds: float = 0.2) -> None:
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(1); audio.setsampwidth(2); audio.setframerate(44100)
        audio.writeframes(b"\x00\x00" * int(44100 * seconds))

class Zonos3CpuTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.root = Path(self.temp.name)
        self.model = self.root / "gguf"; self.model.mkdir()
        for name in ("backbone-ptq.gguf", "zac-keep2.gguf", "spk-encoder.gguf"):
            (self.model / name).write_bytes(b"model")
        self.reference = self.root / "voice-reference.wav"; write_wav(self.reference)
        self.cli = self.root / "zonos3-cli"; self.cli.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8"); self.cli.chmod(0o755)
    def tearDown(self): self.temp.cleanup()
    def test_cpu_clone_command_uses_private_reference_and_marathi(self):
        calls = []
        def runner(command, **kwargs):
            calls.append((command, kwargs)); write_wav(Path(command[4]))
        backend = Zonos3CpuVoiceCloner(self.model, self.reference, cli_path=self.cli, threads=3, runner=runner)
        result = backend("नमस्कार, ही माझ्या आवाजातील चाचणी आहे.", "mr", self.root / "out.wav")
        command, kwargs = calls[0]
        self.assertIn("--clone", command)
        self.assertEqual(command[command.index("--clone") + 1], str(self.reference))
        self.assertIn("--cpu", command)
        self.assertIn("--spk-encoder", command)
        self.assertIn("--zac", command)
        self.assertNotIn("--threads", command)
        self.assertEqual(kwargs["env"]["OMP_NUM_THREADS"], "3")
        self.assertEqual(kwargs["env"]["SPK_THREADS"], "3")
        self.assertEqual(kwargs["env"]["ZAC_THREADS"], "3")
        self.assertEqual(result["provider"], "ZONOS3-Mini")
        self.assertEqual(result["language"], "mr")
        self.assertEqual(result["sample_rate"], 44100)
    def test_rejects_missing_private_reference(self):
        with self.assertRaisesRegex(DialogueAudioError, "files are missing"):
            Zonos3CpuVoiceCloner(self.model, self.root / "missing.wav", cli_path=self.cli)
    def test_rejects_unsupported_language(self):
        backend = Zonos3CpuVoiceCloner(self.model, self.reference, cli_path=self.cli)
        with self.assertRaisesRegex(DialogueAudioError, "Unsupported"):
            backend("Hello", "xx", self.root / "out.wav")
    def test_rejects_invalid_output(self):
        def runner(command, **kwargs): Path(command[4]).write_bytes(b"not a wav file")
        backend = Zonos3CpuVoiceCloner(self.model, self.reference, cli_path=self.cli, runner=runner)
        with self.assertRaisesRegex(DialogueAudioError, "not a readable WAV"):
            backend("नमस्कार", "mr", self.root / "out.wav")

if __name__ == "__main__": unittest.main()