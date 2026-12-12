"""Offline audio-envelope lip sync for the UNTRACED 2D renderer."""
from __future__ import annotations

import math
import os
import struct
import subprocess
from pathlib import Path
from typing import Sequence


def _ffmpeg_subprocess_env() -> dict[str, str]:
    """Exclude large project payloads from FFmpeg's exec environment."""
    allowed = {
        "PATH", "HOME", "TMPDIR", "TEMP", "TMP", "LANG", "LC_ALL",
        "LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH", "SYSTEMROOT", "WINDIR", "PATHEXT",
    }
    return {key: value for key, value in os.environ.items() if key in allowed}


def rms_to_mouth_timeline(
    samples: Sequence[int],
    sample_rate: int = 16000,
    fps: int = 24,
    threshold: float = 0.018,
    open_state: str = "open",
    closed_state: str = "closed",
    medium_state: str | None = "half",
    open_threshold: float = 0.08,
) -> list[dict[str, float | str]]:
    """Convert mono signed-16 PCM into stable closed/half/open mouth keyframes.

    threshold is the silence-to-speaking gate. With medium_state enabled,
    values between threshold and open_threshold select that state; louder
    frames select open_state. Set medium_state=None for legacy binary behavior.
    """
    if sample_rate <= 0 or fps <= 0 or not 0 < threshold <= 1:
        raise ValueError("sample_rate, fps and threshold must be positive and valid")
    if not 0 < open_threshold <= 1 or open_threshold <= threshold:
        raise ValueError("open_threshold must be greater than threshold and at most 1")
    if not open_state or not closed_state or (medium_state is not None and not medium_state):
        raise ValueError("mouth state names must be non-empty")
    window = max(1, round(sample_rate / fps))
    states: list[str] = []
    for start in range(0, len(samples), window):
        chunk = samples[start:start + window]
        if not chunk:
            continue
        rms = math.sqrt(sum((sample / 32768.0) ** 2 for sample in chunk) / len(chunk))
        if rms < threshold:
            state = closed_state
        elif medium_state is not None and rms < open_threshold:
            state = medium_state
        else:
            state = open_state
        states.append(state)
    # A three-frame median removes isolated audio-envelope pops without
    # delaying sustained speech or changing the authored audio timing.
    for index in range(1, len(states) - 1):
        if states[index - 1] == states[index + 1] != states[index]:
            states[index] = states[index - 1]
    timeline: list[dict[str, float | str]] = []
    previous = None
    for frame, state in enumerate(states):
        if state != previous:
            timeline.append({"time": frame / fps, "state": state})
            previous = state
    if not timeline:
        timeline.append({"time": 0.0, "state": closed_state})
    return timeline


def audio_file_to_mouth_timeline(
    audio_file: str | Path,
    fps: int = 24,
    threshold: float = 0.018,
    ffmpeg: str = "ffmpeg",
    medium_state: str | None = "half",
    open_threshold: float = 0.08,
) -> list[dict[str, float | str]]:
    """Decode any FFmpeg-supported local audio file to PCM, then derive mouth keyframes."""
    source = Path(audio_file).resolve()
    if not source.is_file():
        raise FileNotFoundError(f"lip-sync audio not found: {source}")
    result = subprocess.run(
        [ffmpeg, "-v", "error", "-i", str(source), "-vn", "-ac", "1", "-ar", "16000",
         "-f", "s16le", "pipe:1"],
        check=True, capture_output=True, env=_ffmpeg_subprocess_env(),
    )
    usable = len(result.stdout) - (len(result.stdout) % 2)
    samples = [item[0] for item in struct.iter_unpack("<h", result.stdout[:usable])]
    return rms_to_mouth_timeline(
        samples, 16000, fps, threshold,
        medium_state=medium_state, open_threshold=open_threshold,
    )


# ARPAbet-to-viseme mapping. These labels are stable rig-state names; projects may
# override the mapping when their mouth artwork uses a different state vocabulary.
DEFAULT_PHONEME_VISEMES = {
    "P": "PP", "B": "PP", "M": "PP",
    "F": "FF", "V": "FF",
    "TH": "TH", "DH": "TH",
    "T": "DD", "D": "DD", "N": "DD", "L": "DD",
    "K": "kk", "G": "kk", "NG": "kk",
    "CH": "CH", "JH": "CH", "SH": "CH", "ZH": "CH",
    "S": "SS", "Z": "SS",
    "R": "RR", "ER": "RR",
    "AA": "AA", "AH": "AA", "AO": "AA", "AE": "E",
    "EH": "E", "EY": "E", "IH": "I", "IY": "I",
    "OW": "O", "OY": "O", "UH": "U", "UW": "U",
    "W": "U", "Y": "I", "H": "AA",
}


def phonemes_to_viseme_timeline(
    phoneme_events: Sequence[dict],
    *,
    duration_seconds: float,
    phoneme_map: dict[str, str] | None = None,
    silence_state: str = "sil",
) -> list[dict[str, float | str]]:
    """Compile timed phoneme intervals (e.g. from a forced aligner) to rig viseme states.

    Events use seconds and ARPAbet labels: {start, end, phoneme}. This function
    does not perform speech recognition or forced alignment; it deterministically
    converts already-timed phonemes into mouth-state keyframes.
    """
    duration = float(duration_seconds)
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("duration_seconds must be positive and finite")
    if not isinstance(phoneme_events, (list, tuple)):
        raise ValueError("phoneme_events must be a sequence")
    mapping = dict(DEFAULT_PHONEME_VISEMES)
    if phoneme_map is not None:
        if not isinstance(phoneme_map, dict):
            raise ValueError("phoneme_map must be an object")
        for key, value in phoneme_map.items():
            if not str(key).strip() or not str(value).strip():
                raise ValueError("phoneme_map keys and states must be non-empty")
            mapping[str(key).strip().upper()] = str(value).strip()
    normalized = []
    for index, event in enumerate(phoneme_events, start=1):
        if not isinstance(event, dict):
            raise ValueError(f"phoneme event {index} must be an object")
        try:
            start, end = float(event["start"]), float(event["end"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"phoneme event {index} requires numeric start and end") from exc
        phoneme = str(event.get("phoneme", "")).strip().upper()
        if not phoneme or phoneme not in mapping:
            raise ValueError(f"phoneme event {index} has an unmapped phoneme: {phoneme!r}")
        if not math.isfinite(start) or not math.isfinite(end) or start < 0 or end <= start or end > duration:
            raise ValueError(f"phoneme event {index} has an invalid time interval")
        normalized.append((start, end, mapping[phoneme]))
    normalized.sort(key=lambda item: (item[0], item[1]))
    timeline: list[dict[str, float | str]] = []
    previous_end = 0.0
    current_state = silence_state
    # Preserve an explicit closed-mouth keyframe when speech starts after t=0.
    # Without it, the renderer has no defined mouth pose during the leading gap.
    if normalized and normalized[0][0] > 1e-6:
        timeline.append({"time": 0.0, "state": silence_state})
    for index, (start, end, state) in enumerate(normalized):
        if start < previous_end - 1e-6:
            raise ValueError("phoneme events must not overlap")
        if start > previous_end + 1e-6 and current_state != silence_state:
            timeline.append({"time": previous_end, "state": silence_state})
            current_state = silence_state
        if state != current_state:
            timeline.append({"time": start, "state": state})
            current_state = state
        elif not timeline:
            # A phoneme beginning at t=0 must replace, not follow, an initial silence key.
            timeline.append({"time": start, "state": state})
        previous_end = max(previous_end, end)
        next_start = normalized[index + 1][0] if index + 1 < len(normalized) else None
        # Keep the mouth pose across adjacent phonemes; close only across a real gap.
        if next_start is None or next_start > end + 1e-6:
            if current_state != silence_state:
                timeline.append({"time": end, "state": silence_state})
                current_state = silence_state
    if not timeline:
        timeline.append({"time": 0.0, "state": silence_state})
    return timeline


def phonemes_to_rig_state_timeline(
    phoneme_events: Sequence[dict],
    *,
    duration_seconds: float,
    available_states: Sequence[str],
    phoneme_map: dict[str, str] | None = None,
    silence_state: str | None = None,
) -> list[dict[str, float | str]]:
    """Map timed phonemes onto states that the selected rig part actually owns.

    Reference-guided rigs commonly expose closed/half/open mouth art rather than
    a complete ARPAbet viseme atlas. This adapter keeps exact MFA timing while
    collapsing phoneme classes only to available, validated rig states.
    """
    states = {str(value).strip() for value in available_states if str(value).strip()}
    if not states:
        raise ValueError("the selected rig mouth part has no declared expression states")
    selected_silence = silence_state or ("closed" if "closed" in states else "sil" if "sil" in states else "")
    if selected_silence not in states:
        raise ValueError("the selected rig mouth part must provide a closed/silence state")

    if set(DEFAULT_PHONEME_VISEMES.values()).issubset(states):
        mapping = dict(DEFAULT_PHONEME_VISEMES)
    else:
        open_state = "open" if "open" in states else ""
        medium_state = "half" if "half" in states else open_state
        closed_state = "closed" if "closed" in states else selected_silence
        if not open_state or not medium_state:
            raise ValueError("rig requires open and/or half mouth states for phoneme lip-sync")
        mapping = {}
        bilabials = {"P", "B", "M"}
        vowels = {"AA", "AH", "AO", "AE", "EH", "EY", "IH", "IY", "OW", "OY", "UH", "UW"}
        for phoneme in DEFAULT_PHONEME_VISEMES:
            mapping[phoneme] = closed_state if phoneme in bilabials else open_state if phoneme in vowels else medium_state
    if phoneme_map is not None:
        if not isinstance(phoneme_map, dict):
            raise ValueError("phoneme_map must be an object")
        for key, value in phoneme_map.items():
            if not str(key).strip() or not str(value).strip():
                raise ValueError("phoneme_map keys and states must be non-empty")
            mapping[str(key).strip().upper()] = str(value).strip()

    unknown = sorted({value for value in mapping.values() if value not in states})
    if unknown:
        raise ValueError("phoneme map references rig states that do not exist: " + ", ".join(unknown))
    return phonemes_to_viseme_timeline(
        phoneme_events,
        duration_seconds=duration_seconds,
        phoneme_map=mapping,
        silence_state=selected_silence,
    )
