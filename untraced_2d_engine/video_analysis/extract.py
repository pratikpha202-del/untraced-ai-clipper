"""Deterministic, offline video inspection and frame sampling.

This module extracts metadata, timestamped frame samples and optional visual
motion scores. It does not claim to recover occluded pixels, clean object
cutouts, character artwork, or an animation rig.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any


class VideoAnalysisError(ValueError):
    """Raised when source media cannot be inspected or sampled."""


def _run(command: list[str]) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(command, check=True, capture_output=True, text=True)
    except FileNotFoundError as exc:
        raise VideoAnalysisError(f"required executable not found: {command[0]}") from exc
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or str(exc))[-2500:]
        raise VideoAnalysisError(f"{command[0]} failed: {detail}") from exc


def summarize_probe(payload: dict[str, Any]) -> dict[str, Any]:
    """Normalize ffprobe JSON into stable video/audio metadata."""
    streams = payload.get("streams") or []
    video = next((item for item in streams if item.get("codec_type") == "video"), None)
    if not video:
        raise VideoAnalysisError("source contains no video stream")
    audio = next((item for item in streams if item.get("codec_type") == "audio"), None)
    try:
        duration = float(payload.get("format", {}).get("duration") or video.get("duration"))
    except (TypeError, ValueError) as exc:
        raise VideoAnalysisError("source duration is missing or invalid") from exc
    if duration <= 0:
        raise VideoAnalysisError("source duration must be positive")
    return {
        "duration_seconds": round(duration, 6),
        "width": int(video.get("width") or 0),
        "height": int(video.get("height") or 0),
        "frame_rate": video.get("avg_frame_rate") or video.get("r_frame_rate") or "unknown",
        "video_codec": video.get("codec_name") or "unknown",
        "has_audio": audio is not None,
        "audio_codec": audio.get("codec_name") if audio else None,
    }


def sample_frame_times(duration: float, interval_seconds: float = 1.0) -> list[float]:
    """Return deterministic sample timestamps, including a final endpoint sample."""
    if duration <= 0 or interval_seconds <= 0:
        raise ValueError("duration and interval_seconds must be positive")
    times = []
    cursor = 0.0
    while cursor < duration:
        times.append(round(cursor, 6))
        cursor += interval_seconds
    final = round(max(0.0, duration - 0.001), 6)
    if not times or final - times[-1] > interval_seconds * 0.25:
        times.append(final)
    return times


def _motion_scores(frame_paths: list[Path]) -> list[dict[str, float | str]]:
    try:
        from PIL import Image, ImageChops, ImageStat
    except ImportError:
        return []
    scores: list[dict[str, float | str]] = []
    previous = None
    for path in frame_paths:
        with Image.open(path) as source:
            current = source.convert("L").resize((160, 284))
        if previous is not None:
            difference = ImageChops.difference(previous, current)
            score = sum(ImageStat.Stat(difference).mean) / 255.0
            scores.append({"frame": path.name, "mean_absolute_difference": round(score, 6)})
        previous = current.copy()
        current.close()
    if previous is not None:
        previous.close()
    return scores


def analyze_video(
    source: str | Path,
    output_dir: str | Path,
    *,
    sample_interval_seconds: float = 1.0,
) -> dict[str, Any]:
    """Probe a local video, extract representative JPEG frames and write JSON."""
    source_path = Path(source).expanduser().resolve()
    if not source_path.is_file() or source_path.stat().st_size == 0:
        raise VideoAnalysisError(f"source video missing or empty: {source_path}")
    if not shutil.which("ffprobe") or not shutil.which("ffmpeg"):
        raise VideoAnalysisError("FFmpeg and ffprobe are required for video analysis")
    if sample_interval_seconds <= 0:
        raise VideoAnalysisError("sample interval must be positive")
    probe = _run([
        "ffprobe", "-v", "error", "-show_streams", "-show_format",
        "-of", "json", str(source_path),
    ])
    metadata = summarize_probe(json.loads(probe.stdout))
    out = Path(output_dir).expanduser().resolve()
    frames_dir = out / "sampled_frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    interval = float(sample_interval_seconds)
    timestamps = sample_frame_times(metadata["duration_seconds"], interval)
    if len(timestamps) > 1000:
        raise VideoAnalysisError(
            f"sampling would create {len(timestamps)} frames; increase the interval "
            "so the analysis stays at or below 1000 frames"
        )
    frames: list[Path] = []
    for index, timestamp in enumerate(timestamps, start=1):
        frame_path = frames_dir / f"frame_{index:06d}.jpg"
        # Seek after opening the input for accurate per-frame timestamps, including
        # the final near-end sample. This avoids assuming CFR source media.
        _run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(source_path), "-ss", f"{timestamp:.6f}",
            "-frames:v", "1", "-q:v", "3", str(frame_path),
        ])
        if not frame_path.is_file() or frame_path.stat().st_size == 0:
            raise VideoAnalysisError(f"FFmpeg could not extract frame at {timestamp:.3f}s")
        frames.append(frame_path)
    motion = _motion_scores(frames)
    manifest = {
        "source_file": source_path.name,
        "metadata": metadata,
        "sampling": {"interval_seconds": interval, "frame_count": len(frames),
                     "timestamps_seconds": timestamps[:len(frames)]},
        "frames": [str(path.relative_to(out)) for path in frames],
        "frame_motion": motion,
        "capabilities": {
            "frame_extraction": "complete",
            "motion_measurement": "complete" if motion else "unavailable_without_Pillow",
            "pose_landmarks": "not_run",
            "segmentation_masks": "not_run",
            "clean_asset_reconstruction": "requires_review_and_source_visibility",
            "occluded_content_recovery": "not_possible_from_source_frames_alone",
            "animation_retargeting": "not_run",
        },
        "limitations": [
            "Frame samples and motion scores are measurements, not character artwork.",
            "Segmentation masks do not guarantee clean, independent object assets.",
            "Pixels hidden behind an object cannot be recovered if they never appear in the source.",
            "Pose landmarks require a separate pose model and do not constitute a 2D rig.",
        ],
    }
    manifest_path = out / "video_analysis.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    manifest["manifest_path"] = str(manifest_path)
    return manifest
