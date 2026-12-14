"""CPU-only ZONOS3-Mini voice cloning for UNTRACED narration.

The native GGML runtime keeps inference local to the ephemeral CPU render
runner. Voice identity is derived from the user's private reference WAV; no
hosted TTS provider or GPU is used.
"""
from __future__ import annotations

import hashlib
import os
import subprocess
import wave
from pathlib import Path
from typing import Any

from services.tts_text import sanitize_tts_text


SUPPORTED_LANGUAGES = {
    "mr", "marathi", "hi", "hindi", "bn", "bengali", "ta", "tamil",
    "te", "telugu", "gu", "gujarati", "kn", "kannada", "ml",
    "malayalam", "pa", "punjabi", "or", "odia", "ur", "urdu",
    "en", "english",
}


class Zonos3TtsError(RuntimeError):
    """Raised when CPU voice cloning cannot produce a verified narration WAV."""


def _validate_wav(path: Path) -> dict[str, Any]:
    if not path.is_file() or path.stat().st_size <= 44:
        raise Zonos3TtsError("ZONOS3-Mini did not create a valid WAV output.")
    try:
        with wave.open(str(path), "rb") as audio:
            channels = audio.getnchannels()
            sample_rate = audio.getframerate()
            frames = audio.getnframes()
            sample_width = audio.getsampwidth()
    except (wave.Error, OSError) as exc:
        raise Zonos3TtsError(f"ZONOS3-Mini output is not a readable WAV: {exc}") from exc
    if channels != 1 or sample_rate != 44100 or frames <= 0 or sample_width != 2:
        raise Zonos3TtsError(
            "ZONOS3-Mini output must be non-empty 44.1 kHz mono PCM16 WAV "
            f"(got {sample_rate} Hz, {channels} channels, {sample_width * 8}-bit)."
        )
    return {
        "sample_rate": sample_rate,
        "channels": channels,
        "duration_seconds": frames / sample_rate,
        "size_bytes": path.stat().st_size,
    }


class Zonos3CpuNarrator:
    """Synthesize approved narration in the owner's voice using a local GGML CLI."""

    def __init__(
        self,
        *,
        cli_path: str | Path,
        backbone_path: str | Path,
        reference_audio: str | Path,
        cache_dir: str | Path,
        seed: int = 1,
        timeout_seconds: int = 7200,
    ) -> None:
        self.cli_path = Path(cli_path).expanduser().resolve()
        self.backbone_path = Path(backbone_path).expanduser().resolve()
        self.reference_audio = Path(reference_audio).expanduser().resolve()
        self.cache_dir = Path(cache_dir).expanduser().resolve()
        self.embedding_path = self.cache_dir / "owner-speaker-embedding.npy"
        self.seed = int(seed)
        self.timeout_seconds = int(timeout_seconds)
        if not self.cli_path.is_file():
            raise Zonos3TtsError(f"ZONOS3 CPU CLI is missing: {self.cli_path}")
        if not os.access(self.cli_path, os.X_OK):
            raise Zonos3TtsError(f"ZONOS3 CPU CLI is not executable: {self.cli_path}")
        if not self.backbone_path.is_file():
            raise Zonos3TtsError(f"ZONOS3 GGUF backbone is missing: {self.backbone_path}")
        if not self.reference_audio.is_file() or self.reference_audio.stat().st_size <= 44:
            raise Zonos3TtsError("The private owner voice reference WAV is missing or empty.")
        if self.seed < 0 or self.timeout_seconds < 1:
            raise Zonos3TtsError("ZONOS3 seed and timeout settings are invalid.")
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    def synthesize(
        self,
        text: str,
        language: str,
        output_file: str | Path,
    ) -> dict[str, Any]:
        try:
            spoken_text = sanitize_tts_text(text)
        except ValueError as exc:
            raise Zonos3TtsError(str(exc)) from exc
        lang = str(language or "").strip().lower()
        if lang not in SUPPORTED_LANGUAGES:
            raise Zonos3TtsError(f"ZONOS3-Mini does not list the requested language: {lang}")
        if not spoken_text:
            raise Zonos3TtsError("Approved narration text is empty.")

        output = Path(output_file).expanduser().resolve()
        output.parent.mkdir(parents=True, exist_ok=True)
        output.unlink(missing_ok=True)
        self.embedding_path.unlink(missing_ok=True)

        # Keep every text argument comfortably below Linux's per-argument
        # limit. Long approved scripts are synthesized in sequential chunks
        # and concatenated as PCM WAV, preserving the same voice reference.
        # Hard-cap the actual argument even when the input contains a single
        # extremely long token with no whitespace. Linux limits each argv
        # string by bytes, so a fixed 1200-character cap is safely below it
        # even for four-byte UTF-8 characters.
        chunks: list[str] = []
        remaining = spoken_text
        while remaining:
            if len(remaining) <= 1200:
                chunk = remaining.strip()
                remaining = ""
            else:
                split_at = remaining.rfind(" ", 0, 1201)
                if split_at <= 0:
                    split_at = 1200
                chunk = remaining[:split_at].strip()
                remaining = remaining[split_at:].lstrip()
            if chunk:
                chunks.append(chunk)
        if not chunks:
            raise Zonos3TtsError("Approved narration text is empty.")

        # GitHub Actions can expose a very large environment (including
        # workflow payloads and runner metadata). Passing all of it to execve
        # can exceed Linux ARG_MAX even when each --tts chunk is small.
        # The native CPU CLI only needs its runtime search paths and thread
        # settings; deliberately pass a compact environment.
        env = {
            key: os.environ[key]
            for key in ("PATH", "HOME", "LD_LIBRARY_PATH", "TMPDIR", "LANG", "LC_ALL")
            if os.environ.get(key)
        }
        env["OMP_NUM_THREADS"] = os.environ.get("OMP_NUM_THREADS", "2")
        env["MKL_NUM_THREADS"] = os.environ.get("MKL_NUM_THREADS", "2")
        part_files: list[Path] = []
        stdout_tail = ""
        try:
            for index, chunk in enumerate(chunks):
                estimated_seconds = max(10.0, len(chunk.split()) / 2.3)
                max_rows = min(9000, max(300, int(estimated_seconds * 15 + 90)))
                part = self.cache_dir / f"owner-narration-part-{index:04d}.wav"
                part.unlink(missing_ok=True)
                command = [
                    str(self.cli_path),
                    str(self.backbone_path),
                    "--tts", chunk,
                    str(part),
                    "--clone", str(self.reference_audio),
                    "--save-speaker-embedding", str(self.embedding_path),
                    "--cpu",
                    "--seed", str(self.seed),
                    "--max", str(max_rows),
                ]
                try:
                    completed = subprocess.run(
                        command,
                        check=True,
                        capture_output=True,
                        text=True,
                        timeout=self.timeout_seconds,
                        env=env,
                    )
                    stdout_tail = (completed.stdout or "")[-500:]
                except subprocess.TimeoutExpired as exc:
                    raise Zonos3TtsError(
                        f"ZONOS3 CPU narration chunk {index + 1}/{len(chunks)} exceeded {self.timeout_seconds} seconds."
                    ) from exc
                except FileNotFoundError as exc:
                    raise Zonos3TtsError(f"ZONOS3 CPU CLI could not be started: {exc}") from exc
                except subprocess.CalledProcessError as exc:
                    detail = (exc.stderr or exc.stdout or str(exc)).strip()
                    raise Zonos3TtsError(f"ZONOS3 CPU synthesis failed in chunk {index + 1}: {detail[-1800:]}") from exc
                _validate_wav(part)
                part_files.append(part)

            # Concatenate validated mono PCM16 WAV frames without re-encoding.
            with wave.open(str(part_files[0]), "rb") as first:
                params = first.getparams()
                if (params.nchannels, params.sampwidth, params.framerate, params.comptype) != (1, 2, 44100, "NONE"):
                    raise Zonos3TtsError("ZONOS3 chunk WAV format is incompatible with the required mono PCM16 output.")
                frames = [first.readframes(first.getnframes())]
            for part in part_files[1:]:
                with wave.open(str(part), "rb") as audio:
                    other = audio.getparams()
                    if (other.nchannels, other.sampwidth, other.framerate, other.comptype) != (1, 2, 44100, "NONE"):
                        raise Zonos3TtsError("ZONOS3 chunk WAV formats do not match.")
                    frames.append(audio.readframes(audio.getnframes()))
            with wave.open(str(output), "wb") as merged:
                merged.setnchannels(1)
                merged.setsampwidth(2)
                merged.setframerate(44100)
                for frame_data in frames:
                    merged.writeframesraw(frame_data)
        finally:
            for part in part_files:
                part.unlink(missing_ok=True)

        metadata = _validate_wav(output)
        if not self.embedding_path.is_file() or self.embedding_path.stat().st_size < 64:
            raise Zonos3TtsError("ZONOS3 did not save the reusable owner speaker embedding.")
        digest = hashlib.sha256(self.reference_audio.read_bytes()).hexdigest()
        return {
            "status": "ready",
            "provider": "ZONOS3-Mini GGML CPU",
            "model_id": "Zyphra/ZONOS3-Mini",
            "language": lang,
            "reference_sha256": digest,
            "speaker_embedding": str(self.embedding_path),
            "output_file": str(output),
            **metadata,
            "stdout_tail": stdout_tail,
        }


def render_owner_narration(
    project: dict[str, Any],
    *,
    cli_path: str | Path,
    backbone_path: str | Path,
    reference_audio: str | Path,
    output_file: str | Path,
    cache_dir: str | Path,
    seed: int = 1,
) -> dict[str, Any]:
    """Read the exact approved narration file and render it in the owner's voice."""
    files = project.get("files") or {}
    narration = project.get("narration_text") or files.get("scripts/narration.txt")
    if not isinstance(narration, str) or not narration.strip():
        # The Telegram dispatch payload can omit the standalone narration file.
        # Recover the already-approved narration from each scene's narration beat;
        # character dialogue is synthesized separately by the dialogue pipeline.
        production = project.get("production") or {}
        scenes = production.get("scenes") or project.get("scenes") or []
        beats = [
            str(scene.get("narration_beat") or "").strip()
            for scene in scenes
            if isinstance(scene, dict) and str(scene.get("narration_beat") or "").strip()
        ]
        narration = "\\n\\n".join(beats)
    if not isinstance(narration, str) or not narration.strip():
        raise Zonos3TtsError(
            "Approved narration text is missing: no scripts/narration.txt or scene narration beats were supplied."
        )
    language = (project.get("script") or {}).get("language") or "mr"
    narrator = Zonos3CpuNarrator(
        cli_path=cli_path,
        backbone_path=backbone_path,
        reference_audio=reference_audio,
        cache_dir=cache_dir,
        seed=seed,
    )
    return narrator.synthesize(narration, language, output_file)
