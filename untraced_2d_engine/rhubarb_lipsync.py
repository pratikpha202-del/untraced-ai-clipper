"""Optional CPU-only Rhubarb Lip Sync bridge for the owned 2D renderer.

Rhubarb is an external, free CLI. This module never downloads binaries and never
silently substitutes amplitude lip-sync when phoneme analysis was requested.
"""
from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Sequence


class RhubarbLipSyncError(RuntimeError):
    """Rhubarb could not produce a valid mouth-cue timeline."""


def rhubarb_audio_to_rig_state_timeline(
    audio_file: str | Path,
    *,
    available_states: Sequence[str],
    recognizer: str = "phonetic",
    dialog_text: str | None = None,
    shape_map: dict[str, str] | None = None,
    silence_state: str | None = None,
    ffmpeg: str = "ffmpeg",
    executable: str | None = None,
    timeout_seconds: int = 180,
) -> list[dict[str, float | str]]:
    """Run Rhubarb on local audio and map its A-H/X cues to the selected rig.

    Use recognizer="pocketSphinx" for English or "phonetic" for non-English
    speech. The phonetic recognizer is language-independent but less precise.
    """
    source = Path(audio_file).resolve()
    if not source.is_file():
        raise FileNotFoundError(f"lip-sync audio not found: {source}")
    if recognizer not in {"pocketSphinx", "phonetic"}:
        raise RhubarbLipSyncError("recognizer must be 'pocketSphinx' or 'phonetic'")
    if not isinstance(timeout_seconds, int) or not 1 <= timeout_seconds <= 900:
        raise RhubarbLipSyncError("timeout_seconds must be between 1 and 900")
    binary = executable or os.environ.get("RHUBARB_BIN") or shutil.which("rhubarb")
    if not binary:
        raise RhubarbLipSyncError(
            "Rhubarb CLI is not installed; install the free Rhubarb Lip Sync binary "
            "or use audio_lipsync.recognizer='amplitude'."
        )

    states = {str(value).strip() for value in available_states if str(value).strip()}
    if not states:
        raise RhubarbLipSyncError("the selected mouth rig part has no declared states")
    exact_shapes = set("ABCDEFGHX").issubset(states)
    if not exact_shapes and not ({"half", "open"} & states):
        raise RhubarbLipSyncError(
            "mouth rig needs A-H/X artwork or at least one 'half'/'open' state"
        )
    selected_silence = silence_state or (
        "closed" if "closed" in states else "X" if "X" in states else ""
    )
    if selected_silence not in states:
        raise RhubarbLipSyncError("the selected mouth rig part must provide a closed/X silence state")

    # Prefer exact Rhubarb shape artwork when the rig has it. Otherwise collapse
    # the nine standard shapes to a simple closed/half/open rig without pretending
    # that the simplified rig contains full phoneme artwork.
    defaults = {
        "X": selected_silence,
        "A": "closed" if "closed" in states else selected_silence,
        "F": "closed" if "closed" in states else selected_silence,
        "B": "half" if "half" in states else ("open" if "open" in states else selected_silence),
        "C": "half" if "half" in states else ("open" if "open" in states else selected_silence),
        "G": "half" if "half" in states else ("open" if "open" in states else selected_silence),
        "H": "half" if "half" in states else ("open" if "open" in states else selected_silence),
        "D": "open" if "open" in states else ("half" if "half" in states else selected_silence),
        "E": "open" if "open" in states else ("half" if "half" in states else selected_silence),
    }
    for shape in defaults:
        if shape in states:
            defaults[shape] = shape
    if shape_map is not None:
        if not isinstance(shape_map, dict):
            raise RhubarbLipSyncError("rhubarb_map must be an object")
        for key, value in shape_map.items():
            shape = str(key).strip().upper()
            state = str(value).strip()
            if shape not in defaults or not state:
                raise RhubarbLipSyncError(f"invalid Rhubarb shape mapping: {key!r}")
            defaults[shape] = state
    unknown = sorted(set(defaults.values()) - states)
    if unknown:
        raise RhubarbLipSyncError("Rhubarb map references rig states that do not exist: " + ", ".join(unknown))

    with tempfile.TemporaryDirectory(prefix="untraced-rhubarb-") as raw:
        temp = Path(raw)
        wav = temp / "dialog.wav"
        output = temp / "mouth-cues.json"
        transcript = temp / "dialog.txt"
        try:
            convert = subprocess.run(
                [ffmpeg, "-v", "error", "-y", "-i", str(source), "-vn", "-ac", "1",
                 "-ar", "16000", str(wav)],
                check=False, capture_output=True, text=True, timeout=timeout_seconds,
            )
        except subprocess.TimeoutExpired as exc:
            raise RhubarbLipSyncError(f"FFmpeg audio conversion timed out after {timeout_seconds}s") from exc
        if convert.returncode != 0 or not wav.is_file() or wav.stat().st_size == 0:
            detail = (convert.stderr or convert.stdout or "FFmpeg audio conversion failed").strip()
            raise RhubarbLipSyncError(detail[-2000:])
        command = [str(binary), "--recognizer", recognizer, "--exportFormat", "json",
                   "--output", str(output), str(wav)]
        if dialog_text:
            transcript.write_text(str(dialog_text), encoding="utf-8")
            command[1:1] = ["--dialogFile", str(transcript)]
        try:
            result = subprocess.run(
                command, check=False, capture_output=True, text=True, timeout=timeout_seconds,
            )
        except subprocess.TimeoutExpired as exc:
            raise RhubarbLipSyncError(f"Rhubarb timed out after {timeout_seconds}s") from exc
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "Rhubarb analysis failed").strip()
            raise RhubarbLipSyncError(detail[-2000:])
        try:
            payload = json.loads(output.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise RhubarbLipSyncError(f"Rhubarb did not create valid JSON output: {exc}") from exc

    cues = payload.get("mouthCues") if isinstance(payload, dict) else None
    metadata = payload.get("metadata") if isinstance(payload, dict) else None
    try:
        duration = float(metadata.get("duration")) if isinstance(metadata, dict) else 0.0
    except (TypeError, ValueError):
        duration = 0.0
    if not math.isfinite(duration) or duration <= 0 or not isinstance(cues, list) or not cues:
        raise RhubarbLipSyncError("Rhubarb output is missing a positive duration or mouthCues")

    timeline: list[dict[str, float | str]] = []
    previous_end = 0.0
    for index, cue in enumerate(cues, start=1):
        if not isinstance(cue, dict):
            raise RhubarbLipSyncError(f"mouth cue {index} must be an object")
        try:
            start, end = float(cue["start"]), float(cue["end"])
        except (KeyError, TypeError, ValueError) as exc:
            raise RhubarbLipSyncError(f"mouth cue {index} requires numeric start/end") from exc
        shape = str(cue.get("value", "")).strip().upper()
        if shape not in defaults:
            raise RhubarbLipSyncError(f"mouth cue {index} has unsupported shape {shape!r}")
        if (not math.isfinite(start) or not math.isfinite(end) or start < 0
                or end <= start or end > duration + 0.03 or start < previous_end - 0.03):
            raise RhubarbLipSyncError(f"mouth cue {index} has invalid or overlapping timing")
        state = defaults[shape]
        if not timeline and start > 1e-6:
            timeline.append({"time": 0.0, "state": selected_silence})
        elif timeline and start > previous_end + 1e-6 and timeline[-1]["state"] != selected_silence:
            timeline.append({"time": previous_end, "state": selected_silence})
        if not timeline or timeline[-1]["state"] != state:
            timeline.append({"time": min(start, duration), "state": state})
        previous_end = end
    if not timeline:
        timeline.append({"time": 0.0, "state": selected_silence})
    if timeline[-1]["state"] != selected_silence:
        timeline.append({"time": duration, "state": selected_silence})
    return timeline
