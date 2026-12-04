"""Reference-video metadata and shot-boundary analysis using FFmpeg.

This module measures source footage; it does not claim to infer character rigs,
acting, or artistic intent. Those remain separate production stages.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any


class ReferenceAnalysisError(RuntimeError):
    """Raised when a reference video cannot be inspected safely."""


def _tool_path(name: str) -> str:
    path = shutil.which(name)
    if not path:
        raise ReferenceAnalysisError(f"Required executable not found on PATH: {name}")
    return path


def _parse_rate(value: str | None) -> float | None:
    if not value or value in {"0/0", "N/A"}:
        return None
    try:
        numerator, denominator = value.split("/", 1)
        denominator_value = float(denominator)
        if denominator_value == 0:
            return None
        return float(numerator) / denominator_value
    except (ValueError, TypeError):
        return None


def _probe(video: Path, ffprobe: str) -> dict[str, Any]:
    command = [
        ffprobe, "-v", "error", "-show_entries",
        "format=duration:stream=codec_type,width,height,avg_frame_rate,r_frame_rate",
        "-of", "json", str(video),
    ]
    try:
        completed = subprocess.run(command, check=True, capture_output=True, text=True)
        payload = json.loads(completed.stdout)
    except (OSError, subprocess.CalledProcessError, json.JSONDecodeError) as exc:
        raise ReferenceAnalysisError(f"ffprobe could not inspect {video}: {exc}") from exc

    streams = payload.get("streams") or []
    video_stream = next((item for item in streams if item.get("codec_type") == "video"), None)
    if not video_stream:
        raise ReferenceAnalysisError("Reference file has no video stream")
    try:
        duration = float(payload["format"]["duration"])
        width, height = int(video_stream["width"]), int(video_stream["height"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ReferenceAnalysisError("Reference video metadata is incomplete") from exc
    if duration <= 0 or width <= 0 or height <= 0:
        raise ReferenceAnalysisError("Reference video has invalid duration or dimensions")
    fps = _parse_rate(video_stream.get("avg_frame_rate")) or _parse_rate(video_stream.get("r_frame_rate"))
    return {
        "duration_seconds": round(duration, 4),
        "width": width,
        "height": height,
        "aspect_ratio": round(width / height, 5),
        "fps": round(fps, 4) if fps else None,
    }


def _detect_cut_times(video: Path, ffmpeg: str, threshold: float) -> list[float]:
    # showinfo reports timestamps of frames selected by FFmpeg's scene detector.
    filter_expression = f"select='gt(scene\\,{threshold:.4f})',showinfo"
    command = [
        ffmpeg, "-hide_banner", "-i", str(video), "-vf", filter_expression,
        "-an", "-vsync", "0", "-f", "null", "-",
    ]
    try:
        completed = subprocess.run(command, check=False, capture_output=True, text=True)
    except OSError as exc:
        raise ReferenceAnalysisError(f"ffmpeg could not analyze {video}: {exc}") from exc
    if completed.returncode != 0:
        detail = (completed.stderr or "").strip()[-1200:]
        raise ReferenceAnalysisError(f"ffmpeg scene detection failed: {detail}")
    timestamps = []
    for match in re.finditer(r"pts_time:([0-9]+(?:\\.[0-9]+)?)", completed.stderr or ""):
        value = float(match.group(1))
        if value > 0:
            timestamps.append(value)
    return sorted(set(timestamps))


def _build_shots(duration: float, cut_times: list[float], min_shot_duration: float) -> list[dict[str, float | int]]:
    if duration <= 0 or min_shot_duration <= 0:
        raise ValueError("duration and min_shot_duration must be positive")
    boundaries = [0.0]
    for cut in sorted(set(cut_times)):
        if cut <= 0 or cut >= duration:
            continue
        if cut - boundaries[-1] >= min_shot_duration and duration - cut >= min_shot_duration:
            boundaries.append(cut)
    boundaries.append(duration)
    return [
        {
            "index": index + 1,
            "start_seconds": round(start, 3),
            "end_seconds": round(end, 3),
            "duration_seconds": round(end - start, 3),
            "sample_seconds": round((start + end) / 2, 3),
        }
        for index, (start, end) in enumerate(zip(boundaries, boundaries[1:]))
    ]


def analyze_reference_video(
    video_path: str | Path,
    *,
    threshold: float = 0.30,
    min_shot_duration: float = 0.60,
    sample_frames_dir: str | Path | None = None,
    ffmpeg: str = "ffmpeg",
    ffprobe: str = "ffprobe",
) -> dict[str, Any]:
    """Return source metadata and detected shot intervals; optionally extract mid-shot frames."""
    video = Path(video_path).expanduser().resolve()
    if not video.is_file():
        raise ReferenceAnalysisError(f"Reference video not found: {video}")
    if not 0.0 < threshold < 1.0:
        raise ValueError("threshold must be between 0 and 1")
    if min_shot_duration <= 0:
        raise ValueError("min_shot_duration must be positive")

    ffmpeg_path, ffprobe_path = _tool_path(ffmpeg), _tool_path(ffprobe)
    metadata = _probe(video, ffprobe_path)
    cuts = _detect_cut_times(video, ffmpeg_path, threshold)
    shots = _build_shots(metadata["duration_seconds"], cuts, min_shot_duration)

    if sample_frames_dir is not None:
        frame_dir = Path(sample_frames_dir).expanduser().resolve()
        frame_dir.mkdir(parents=True, exist_ok=True)
        for shot in shots:
            timestamp = float(shot["sample_seconds"])
            frame_path = frame_dir / f"shot_{int(shot['index']):04d}.jpg"
            command = [
                ffmpeg_path, "-hide_banner", "-loglevel", "error", "-y",
                "-ss", f"{timestamp:.3f}", "-i", str(video), "-frames:v", "1",
                "-vf", "scale=640:-2", "-q:v", "3", str(frame_path),
            ]
            try:
                subprocess.run(command, check=True, capture_output=True, text=True)
            except (OSError, subprocess.CalledProcessError) as exc:
                raise ReferenceAnalysisError(f"Could not extract sample frame at {timestamp:.3f}s: {exc}") from exc
            if not frame_path.is_file() or frame_path.stat().st_size == 0:
                raise ReferenceAnalysisError(f"FFmpeg did not create sample frame: {frame_path}")
            shot["sample_frame"] = str(frame_path)

    return {
        "schema_version": 1,
        "source": str(video),
        "metadata": metadata,
        "analysis": {
            "method": "ffmpeg_scene_change",
            "threshold": threshold,
            "minimum_shot_duration_seconds": min_shot_duration,
            "detected_cut_count": len(cuts),
            "shot_count": len(shots),
        },
        "shots": shots,
    }
