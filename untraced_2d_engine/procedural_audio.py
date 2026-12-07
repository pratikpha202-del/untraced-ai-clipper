"""Offline procedural score generation using the system FFmpeg binary.

This creates a simple, deterministic ambient synth bed. It is not a substitute
for a composed soundtrack, and it makes no network/API calls.
"""
from __future__ import annotations

import math
import subprocess
from pathlib import Path


class ProceduralAudioError(ValueError):
    """Invalid procedural score settings or failed local audio generation."""


_MOODS = {
    "dark_mystery": (65.41, 98.00, 130.81, 155.56),
    "romantic_emotional": (220.00, 277.18, 329.63, 415.30),
    "high_energy_scifi": (55.00, 82.41, 110.00, 164.81),
}


def generate_procedural_bgm(
    output_path: str | Path,
    duration_seconds: float,
    mood: str = "dark_mystery",
    *,
    ffmpeg: str = "ffmpeg",
) -> str:
    """Render a low-level ambient pad WAV with FFmpeg's local sine source."""
    try:
        duration = float(duration_seconds)
    except (TypeError, ValueError) as exc:
        raise ProceduralAudioError("duration_seconds must be numeric") from exc
    if not math.isfinite(duration) or not 0.25 <= duration <= 3600:
        raise ProceduralAudioError("duration_seconds must be between 0.25 and 3600")
    if mood not in _MOODS:
        raise ProceduralAudioError(f"unsupported procedural BGM mood: {mood}")

    target = Path(output_path).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    frequencies = _MOODS[mood]
    command = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y"]
    for frequency in frequencies:
        command.extend([
            "-f", "lavfi", "-i",
            f"sine=frequency={frequency}:sample_rate=22050:duration={duration:.3f}",
        ])

    labels = []
    filters = []
    for index in range(len(frequencies)):
        label = f"tone{index}"
        # Keep each oscillator quiet; four summed tones remain comfortably below clipping.
        filters.append(f"[{index}:a]volume=0.075[{label}]")
        labels.append(f"[{label}]")
    fade = min(1.5, duration / 4)
    fade_out_start = max(0.0, duration - fade)
    filters.append(
        f"{''.join(labels)}amix=inputs={len(labels)}:normalize=0,"
        f"afade=t=in:st=0:d={fade:.3f},"
        f"afade=t=out:st={fade_out_start:.3f}:d={fade:.3f}[aout]"
    )
    command.extend([
        "-filter_complex", ";".join(filters), "-map", "[aout]",
        "-t", f"{duration:.3f}", "-ac", "1", "-ar", "22050",
        "-c:a", "pcm_s16le", str(target),
    ])
    try:
        subprocess.run(command, check=True, capture_output=True, text=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        detail = getattr(exc, "stderr", "") or str(exc)
        raise ProceduralAudioError(f"FFmpeg procedural BGM generation failed: {detail[-1200:]}") from exc
    if not target.is_file() or target.stat().st_size <= 44:
        raise ProceduralAudioError("FFmpeg did not create a valid procedural BGM WAV")
    return str(target)
