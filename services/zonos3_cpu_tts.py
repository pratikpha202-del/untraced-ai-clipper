"""CPU-capable ZONOS3-Mini zero-shot voice cloning adapter.

The user-owned reference recording stays outside the repository. The caller must
provide its private local path (for example, after an authenticated Drive fetch).
No hosted inference, GPU requirement, or implicit model download is used here.
"""
from __future__ import annotations
import os, shutil, subprocess, wave
from pathlib import Path
from typing import Any
from services.dialogue_audio import DialogueAudioError
from services.tts_text import sanitize_tts_text

SUPPORTED_LANGUAGES = {
    "en", "fr", "es", "de", "it", "pt", "nl", "el", "sv", "da", "no",
    "fi", "pl", "cs", "sk", "hu", "ro", "bg", "ru", "uk", "tr", "ar",
    "he", "ka", "zh", "ja", "ko", "vi", "id", "ms", "th", "tl", "hi",
    "bn", "ta", "te", "mr", "gu", "kn", "ml", "pa", "or", "ur",
}

class Zonos3CpuVoiceCloner:
    """Synthesize speech in a consented reference speaker voice on CPU."""
    def __init__(self, model_dir: str | Path, reference_audio: str | Path, *,
                 cli_path: str | Path | None = None, threads: int = 2, runner=None) -> None:
        self.model_dir = Path(model_dir).expanduser().resolve()
        self.backbone = self.model_dir / "backbone-ptq.gguf"
        self.decoder = self.model_dir / "zac-keep2.gguf"
        self.speaker_encoder = self.model_dir / "spk-encoder.gguf"
        self.reference_audio = Path(reference_audio).expanduser().resolve()
        self.cli_path = str(cli_path or os.environ.get("ZONOS3_CLI") or "zonos3-cli")
        if isinstance(threads, bool) or not isinstance(threads, int) or threads < 1:
            raise DialogueAudioError("ZONOS3 CPU threads must be a positive integer.")
        self.threads = threads
        self.runner = runner or subprocess.run
        missing = [str(path) for path in (self.backbone, self.decoder, self.speaker_encoder, self.reference_audio) if not path.is_file()]
        if missing:
            raise DialogueAudioError("ZONOS3 CPU voice cloning files are missing: " + ", ".join(missing))
        if shutil.which(self.cli_path) is None and not Path(self.cli_path).is_file():
            raise DialogueAudioError("ZONOS3 CLI executable was not found: " + self.cli_path)

    def __call__(self, text: str, language: str, output_path: str | Path) -> dict[str, Any]:
        try:
            clean_text = sanitize_tts_text(text)
        except ValueError as exc:
            raise DialogueAudioError(str(exc)) from exc
        code = str(language or "").strip().lower()
        if not clean_text:
            raise DialogueAudioError("ZONOS3 text must not be empty.")
        if code not in SUPPORTED_LANGUAGES:
            raise DialogueAudioError("Unsupported ZONOS3 language: " + code)
        output = Path(output_path).expanduser().resolve()
        output.parent.mkdir(parents=True, exist_ok=True)
        if output.exists():
            output.unlink()
        command = [self.cli_path, str(self.backbone), "--tts", clean_text, str(output),
                   "--clone", str(self.reference_audio), "--zac", str(self.decoder),
                   "--spk-encoder", str(self.speaker_encoder), "--cpu", "--seed", "1"]
        try:
            self.runner(command, check=True, capture_output=True, text=True,
                        env={**os.environ, "OMP_NUM_THREADS": str(self.threads),
                             "SPK_THREADS": str(self.threads), "ZAC_THREADS": str(self.threads)})
        except FileNotFoundError as exc:
            raise DialogueAudioError("ZONOS3 CPU CLI could not be started: " + str(exc)) from exc
        except subprocess.CalledProcessError as exc:
            detail = (exc.stderr or exc.stdout or str(exc)).strip()
            raise DialogueAudioError("ZONOS3 CPU synthesis failed: " + detail[-1200:]) from exc
        if not output.is_file() or output.stat().st_size <= 44:
            raise DialogueAudioError("ZONOS3 did not create a valid WAV output.")
        try:
            with wave.open(str(output), "rb") as audio:
                channels, sample_rate = audio.getnchannels(), audio.getframerate()
                frames, sample_width = audio.getnframes(), audio.getsampwidth()
        except (wave.Error, OSError) as exc:
            raise DialogueAudioError("ZONOS3 output is not a readable WAV: " + str(exc)) from exc
        if channels != 1 or sample_rate not in {24000, 44100} or frames <= 0 or sample_width not in {2, 4}:
            raise DialogueAudioError("ZONOS3 output must be non-empty 24/44.1 kHz mono PCM WAV "
                                     f"(got {sample_rate} Hz, {channels} channels, {sample_width * 8}-bit).")
        return {"output_file": str(output), "sample_rate": sample_rate, "channels": channels,
                "duration_seconds": frames / sample_rate, "provider": "ZONOS3-Mini",
                "language": code, "voice_reference": "private-user-reference", "device": "cpu"}