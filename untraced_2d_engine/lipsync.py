"""Offline audio-envelope lip sync for the UNTRACED 2D renderer."""
from __future__ import annotations

import math
import struct
import subprocess
from pathlib import Path
from typing import Sequence


def rms_to_mouth_timeline(samples: Sequence[int], sample_rate: int = 16000, fps: int = 24,
                          threshold: float = 0.018, open_state: str = "open",
                          closed_state: str = "closed") -> list[dict[str, float | str]]:
    """Convert mono signed-16 PCM into stable open/closed mouth keyframes."""
    if sample_rate <= 0 or fps <= 0 or not 0 < threshold <= 1:
        raise ValueError("sample_rate, fps and threshold must be positive and valid")
    window = max(1, round(sample_rate / fps))
    states: list[str] = []
    for start in range(0, len(samples), window):
        chunk = samples[start:start + window]
        if not chunk:
            continue
        rms = math.sqrt(sum((sample / 32768.0) ** 2 for sample in chunk) / len(chunk))
        states.append(open_state if rms >= threshold else closed_state)
    # Remove single-frame pops by requiring a two-frame state before switching.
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


def audio_file_to_mouth_timeline(audio_file: str | Path, fps: int = 24, threshold: float = 0.018,
                                 ffmpeg: str = "ffmpeg") -> list[dict[str, float | str]]:
    """Decode any FFmpeg-supported local audio file to PCM, then derive mouth keyframes."""
    source = Path(audio_file).resolve()
    if not source.is_file():
        raise FileNotFoundError(f"lip-sync audio not found: {source}")
    result = subprocess.run(
        [ffmpeg, "-v", "error", "-i", str(source), "-vn", "-ac", "1", "-ar", "16000",
         "-f", "s16le", "pipe:1"],
        check=True, capture_output=True,
    )
    usable = len(result.stdout) - (len(result.stdout) % 2)
    samples = [item[0] for item in struct.iter_unpack("<h", result.stdout[:usable])]
    return rms_to_mouth_timeline(samples, 16000, fps, threshold)
