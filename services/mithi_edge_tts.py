"""Local adapter for the Apache-2.0 Mithi v1 Edge text-to-speech model.

The model is installed separately into a local directory; this adapter never
downloads weights or contacts a hosted inference service. It invokes the
model's documented run.py CLI and validates the resulting WAV file.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import wave
from pathlib import Path
from typing import Any

from services.dialogue_audio import DialogueAudioError
from services.tts_text import sanitize_tts_text


SUPPORTED_LANGUAGES = {
    "hi", "en", "bn", "gu", "kn", "ml", "mr", "or", "pa", "ta", "te"
}
SUPPORTED_VOICES = {
    "satvik", "anirban", "nakul", "vasant", "siddhant",
    "charvi", "ahana", "vaidehi", "malini", "jahnavi",
}


class MithiEdgeSynthesizer:
    """Callable local TTS backend compatible with DialogueAudioPipeline."""

    def __init__(
        self,
        model_dir: str | Path,
        *,
        device: str = "cpu",
        threads: int = 4,
        python_executable: str | None = None,
    ) -> None:
        self.model_dir = Path(model_dir).expanduser().resolve()
        self.run_script = self.model_dir / "run.py"
        if not self.run_script.is_file():
            raise DialogueAudioError(
                f"Mithi Edge run.py not found in model directory: {self.model_dir}"
            )
        if device not in {"cpu", "cuda", "auto"}:
            raise DialogueAudioError("device must be cpu, cuda or auto")
        if isinstance(threads, bool) or not isinstance(threads, int) or threads < 1:
            raise DialogueAudioError("threads must be a positive integer")
        self.device = device
        self.threads = threads
        self.python_executable = python_executable or sys.executable

    def __call__(
        self,
        text: str,
        language: str,
        voice_id: str,
        output_path: str | Path,
    ) -> dict[str, Any]:
        try:
            text = sanitize_tts_text(text)
        except ValueError as exc:
            raise DialogueAudioError(str(exc)) from exc
        language = str(language).strip().lower()
        voice_id = str(voice_id).strip().lower()
        if not text:
            raise DialogueAudioError("Mithi Edge text must not be empty")
        if language not in SUPPORTED_LANGUAGES:
            raise DialogueAudioError(f"unsupported Mithi Edge language: {language}")
        if voice_id not in SUPPORTED_VOICES:
            raise DialogueAudioError(f"unsupported Mithi Edge voice: {voice_id}")

        output = Path(output_path).expanduser().resolve()
        output.parent.mkdir(parents=True, exist_ok=True)
        if output.exists():
            output.unlink()

        command = [
            self.python_executable,
            str(self.run_script),
            "--device", self.device,
            "--threads", str(self.threads),
            "--lang", language,
            "--voice", voice_id,
            "--text", text,
            "--out", str(output),
        ]
        try:
            subprocess.run(
                command,
                cwd=str(self.model_dir),
                check=True,
                capture_output=True,
                text=True,
            )
        except FileNotFoundError as exc:
            raise DialogueAudioError(f"Mithi Edge Python executable not found: {exc}") from exc
        except subprocess.CalledProcessError as exc:
            detail = (exc.stderr or exc.stdout or str(exc)).strip()
            raise DialogueAudioError(f"Mithi Edge synthesis failed: {detail}") from exc

        if not output.is_file() or output.stat().st_size <= 44:
            raise DialogueAudioError("Mithi Edge did not create a valid WAV output")
        try:
            with wave.open(str(output), "rb") as wav:
                channels = wav.getnchannels()
                sample_rate = wav.getframerate()
                frames = wav.getnframes()
        except (wave.Error, OSError) as exc:
            raise DialogueAudioError(f"Mithi Edge output is not a readable WAV: {exc}") from exc
        if channels != 1 or sample_rate != 24000 or frames <= 0:
            raise DialogueAudioError(
                "Mithi Edge output must be non-empty 24 kHz mono WAV "
                f"(got {sample_rate} Hz, {channels} channels)"
            )
        return {
            "output_file": str(output),
            "sample_rate": sample_rate,
            "channels": channels,
            "duration_seconds": frames / sample_rate,
            "model": "Oomni/mithi-v1-edge",
            "language": language,
            "voice_id": voice_id,
        }


def download_mithi_edge(model_dir: str | Path) -> None:
    """Explicitly download model files with the Hugging Face CLI.

    This helper is intentionally opt-in; constructing the synthesizer never
    triggers a network download or silently consumes bandwidth.
    """
    target = Path(model_dir).expanduser().resolve()
    if target.exists() and any(target.iterdir()):
        raise DialogueAudioError(
            f"refusing to download into a non-empty directory: {target}"
        )
    hf = shutil.which("hf")
    if hf is None:
        raise DialogueAudioError(
            "Hugging Face CLI is required; install it with: pip install -U huggingface_hub"
        )
    target.mkdir(parents=True, exist_ok=True)
    try:
        subprocess.run(
            [hf, "download", "Oomni/mithi-v1-edge", "--local-dir", str(target)],
            check=True,
            capture_output=True,
            text=True,
        )
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or str(exc)).strip()
        raise DialogueAudioError(f"Mithi Edge download failed: {detail}") from exc
    if not (target / "run.py").is_file():
        raise DialogueAudioError("download completed but Mithi Edge run.py is missing")


class MithiEdgeSessionSynthesizer:
    """In-process Mithi Edge backend; loads model weights once for a whole episode."""

    def __init__(
        self,
        model_dir: str | Path,
        *,
        device: str = "cpu",
        threads: int = 2,
        model_factory=None,
    ) -> None:
        import importlib.util
        import os
        import sys

        self.model_dir = Path(model_dir).expanduser().resolve()
        run_script = self.model_dir / "run.py"
        if not run_script.is_file():
            raise DialogueAudioError(
                f"Mithi Edge run.py not found in model directory: {self.model_dir}"
            )
        if device != "cpu":
            raise DialogueAudioError("Production Mithi Edge synthesis is CPU-only.")
        if isinstance(threads, bool) or not isinstance(threads, int) or threads < 1:
            raise DialogueAudioError("threads must be a positive integer.")
        try:
            if model_factory is None:
                import torch
                torch.set_num_threads(threads)
                sys.path.insert(0, str(self.model_dir))
                spec = importlib.util.spec_from_file_location(
                    "untraced_mithi_edge_run", run_script
                )
                if spec is None or spec.loader is None:
                    raise DialogueAudioError("Could not load the Mithi Edge runtime.")
                module = importlib.util.module_from_spec(spec)
                sys.modules[spec.name] = module
                spec.loader.exec_module(module)
                model_factory = module.Mithi
            previous_cwd = os.getcwd()
            try:
                os.chdir(self.model_dir)
                self.model = model_factory(device="cpu")
            finally:
                os.chdir(previous_cwd)
        except DialogueAudioError:
            raise
        except Exception as exc:
            raise DialogueAudioError(f"Could not initialize Mithi Edge CPU model: {exc}") from exc

    def __call__(
        self,
        text: str,
        language: str,
        voice_id: str,
        output_path: str | Path,
    ) -> dict[str, Any]:
        try:
            text = sanitize_tts_text(text)
        except ValueError as exc:
            raise DialogueAudioError(str(exc)) from exc
        language = str(language).strip().lower()
        voice_id = str(voice_id).strip().lower()
        if not text:
            raise DialogueAudioError("Mithi Edge text must not be empty.")
        if language not in SUPPORTED_LANGUAGES:
            raise DialogueAudioError(f"unsupported Mithi Edge language: {language}")
        if voice_id not in SUPPORTED_VOICES:
            raise DialogueAudioError(f"unsupported Mithi Edge voice: {voice_id}")

        output = Path(output_path).expanduser().resolve()
        output.parent.mkdir(parents=True, exist_ok=True)
        try:
            audio = self.model.synthesize(text, lang=language, voice=voice_id)
            self.model.save(audio, str(output))
        except Exception as exc:
            raise DialogueAudioError(f"Mithi Edge synthesis failed: {exc}") from exc
        if not output.is_file() or output.stat().st_size <= 44:
            raise DialogueAudioError("Mithi Edge did not create a valid WAV output.")
        try:
            with wave.open(str(output), "rb") as wav:
                channels = wav.getnchannels()
                sample_rate = wav.getframerate()
                frames = wav.getnframes()
        except (wave.Error, OSError) as exc:
            raise DialogueAudioError(f"Mithi Edge output is not a readable WAV: {exc}") from exc
        if channels != 1 or sample_rate != 24000 or frames <= 0:
            raise DialogueAudioError(
                "Mithi Edge output must be non-empty 24 kHz mono WAV "
                f"(got {sample_rate} Hz, {channels} channels)."
            )
        return {
            "output_file": str(output),
            "sample_rate": sample_rate,
            "channels": channels,
            "duration_seconds": frames / sample_rate,
            "model": "Oomni/mithi-v1-edge",
            "language": language,
            "voice_id": voice_id,
        }
