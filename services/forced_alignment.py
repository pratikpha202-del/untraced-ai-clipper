"""Local Montreal Forced Aligner adapter for phoneme-timed 2D lip-sync.

This adapter runs an already-installed MFA CLI with user-supplied acoustic and
pronunciation models. It never downloads models and never guesses phoneme
timestamps. Marathi/Hindi support depends on compatible, separately obtained
MFA acoustic and dictionary models.
"""
from __future__ import annotations

import math
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any


class ForcedAlignmentError(RuntimeError):
    """Raised when local forced alignment or TextGrid parsing fails."""


_TIER_RE = re.compile(r"(?ms)^\s*item\s*\[\d+\]\s*:\s*(.*?)(?=^\s*item\s*\[\d+\]\s*:|\Z)")
_INTERVAL_RE = re.compile(r'(?ms)^\s*intervals\s*\[\d+\]\s*:\s*(.*?)(?=^\s*intervals\s*\[\d+\]\s*:|\Z)')
_FIELD_RE = re.compile(r'^\s*(xmin|xmax|name|class|text)\s*=\s*(.*?)\s*$', re.M)


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] == '"':
        return value[1:-1].replace('""', '"')
    return value


def parse_phone_textgrid(
    textgrid: str,
    *,
    phone_tier: str = "phones",
    silence_labels: tuple[str, ...] = ("", "sil", "sp", "spn", "<eps>"),
) -> list[dict[str, float | str]]:
    """Read phone intervals from a Praat long-format TextGrid.

    Tier names are matched exactly. Silence intervals are omitted. Returned
    labels are preserved (apart from surrounding whitespace) so language-
    specific phone inventories can be mapped explicitly to renderer visemes.
    """
    if not isinstance(textgrid, str) or not textgrid.strip():
        raise ForcedAlignmentError("TextGrid content is empty")
    if not isinstance(phone_tier, str) or not phone_tier.strip():
        raise ForcedAlignmentError("phone_tier must be a non-empty string")

    selected = None
    for match in _TIER_RE.finditer(textgrid):
        block = match.group(1)
        fields = {key: _unquote(value) for key, value in _FIELD_RE.findall(block)}
        if fields.get("class") == "IntervalTier" and fields.get("name") == phone_tier:
            selected = block
            break
    if selected is None:
        raise ForcedAlignmentError(f"phone interval tier {phone_tier!r} not found")

    silence = {label.casefold() for label in silence_labels}
    events: list[dict[str, float | str]] = []
    for match in _INTERVAL_RE.finditer(selected):
        fields = {key: _unquote(value) for key, value in _FIELD_RE.findall(match.group(1))}
        if not {"xmin", "xmax", "text"}.issubset(fields):
            raise ForcedAlignmentError("malformed TextGrid phone interval")
        try:
            start, end = float(fields["xmin"]), float(fields["xmax"])
        except ValueError as exc:
            raise ForcedAlignmentError("TextGrid interval bounds must be numeric") from exc
        label = fields["text"].strip()
        if not math.isfinite(start) or not math.isfinite(end) or start < 0 or end <= start:
            raise ForcedAlignmentError("TextGrid contains an invalid phone interval")
        if label.casefold() in silence:
            continue
        events.append({"start": start, "end": end, "phoneme": label})

    if not events:
        raise ForcedAlignmentError(f"phone tier {phone_tier!r} contains no speech phones")
    events.sort(key=lambda event: (float(event["start"]), float(event["end"])))
    previous_end = 0.0
    for event in events:
        if float(event["start"]) < previous_end - 1e-6:
            raise ForcedAlignmentError("phone intervals overlap")
        previous_end = float(event["end"])
    return events


class MontrealForcedAligner:
    """Run MFA align_one locally and return timed phone events from TextGrid."""

    def __init__(
        self,
        *,
        acoustic_model: str | Path,
        dictionary: str | Path,
        phone_tier: str = "phones",
        executable: str = "mfa",
        timeout_seconds: int = 900,
    ) -> None:
        self.acoustic_model = str(acoustic_model)
        self.dictionary = str(dictionary)
        self.phone_tier = phone_tier
        self.executable = executable
        if isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, int) or timeout_seconds < 1:
            raise ForcedAlignmentError("timeout_seconds must be a positive integer")

        if not self.acoustic_model.strip() or not self.dictionary.strip():
            raise ForcedAlignmentError("acoustic_model and dictionary are required")
        self.timeout_seconds = timeout_seconds

    def align(
        self,
        audio_file: str | Path,
        transcript: str,
        *,
        output_dir: str | Path | None = None,
    ) -> dict[str, Any]:
        audio = Path(audio_file).expanduser().resolve()
        if not audio.is_file():
            raise ForcedAlignmentError(f"alignment audio not found: {audio}")
        transcript = str(transcript).strip()
        if not transcript:
            raise ForcedAlignmentError("transcript must not be empty")
        executable = shutil.which(self.executable)
        if executable is None:
            raise ForcedAlignmentError(
                f"MFA executable {self.executable!r} not found; install MFA locally first"
            )

        acoustic = Path(self.acoustic_model).expanduser()
        dictionary = Path(self.dictionary).expanduser()
        if not acoustic.exists():
            raise ForcedAlignmentError(f"MFA acoustic model not found: {acoustic}")
        if not dictionary.exists():
            raise ForcedAlignmentError(f"MFA pronunciation dictionary not found: {dictionary}")

        if output_dir is None:
            temp_context = tempfile.TemporaryDirectory(prefix="untraced-mfa-")
            destination = Path(temp_context.name)
        else:
            temp_context = None
            destination = Path(output_dir).expanduser().resolve()
            destination.mkdir(parents=True, exist_ok=True)

        try:
            with tempfile.TemporaryDirectory(prefix="untraced-mfa-input-") as work_dir:
                work = Path(work_dir)
                corpus_audio = work / "utterance.wav"
                corpus_text = work / "utterance.txt"
                # MFA corpus convention: matching basename for audio and transcript.
                shutil.copy2(audio, corpus_audio)
                corpus_text.write_text(transcript, encoding="utf-8")
                output_grid = destination / "utterance.TextGrid"
                command = [
                    executable, "align_one", str(corpus_audio), str(corpus_text),
                    str(dictionary), str(acoustic), str(output_grid),
                    "--output_format", "long_textgrid",
                ]
                try:
                    completed = subprocess.run(
                        command, check=True, capture_output=True, text=True,
                        timeout=self.timeout_seconds,
                    )
                except subprocess.TimeoutExpired as exc:
                    raise ForcedAlignmentError(
                        f"MFA alignment exceeded {self.timeout_seconds} seconds"
                    ) from exc
                except subprocess.CalledProcessError as exc:
                    detail = (exc.stderr or exc.stdout or str(exc)).strip()
                    raise ForcedAlignmentError(f"MFA alignment failed: {detail}") from exc

            candidates = [output_grid] if output_grid.is_file() else sorted(destination.rglob("*.TextGrid"))
            if len(candidates) != 1:
                raise ForcedAlignmentError(
                    f"MFA must produce exactly one TextGrid; found {len(candidates)}"
                )
            events = parse_phone_textgrid(
                candidates[0].read_text(encoding="utf-8-sig"),
                phone_tier=self.phone_tier,
            )
            result = {
                "status": "phonemes_aligned",
                "aligner": "Montreal Forced Aligner",
                "phone_tier": self.phone_tier,
                "phoneme_events": events,
                "phoneme_count": len(events),
                "textgrid_path": str(candidates[0]) if output_dir is not None else None,
                "stdout": completed.stdout.strip(),
            }
            return result
        finally:
            if temp_context is not None:
                temp_context.cleanup()
