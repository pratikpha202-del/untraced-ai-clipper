"""Post-render MP4 validation using ffprobe; fail closed on incomplete exports."""
from __future__ import annotations

import json
import math
import shutil
import subprocess
from pathlib import Path
from typing import Any


class ExportValidationError(RuntimeError):
    """Raised when a rendered video is not a usable final export."""


def validate_video_export(
    video_path: str,
    *,
    expected_width: int | None = None,
    expected_height: int | None = None,
    require_audio: bool = True,
    ffprobe_bin: str = "ffprobe",
) -> dict[str, Any]:
    """Verify file presence, readable streams, duration, and optional dimensions."""
    path = Path(video_path)
    if path.suffix.lower() != ".mp4":
        raise ExportValidationError("Final export must use the .mp4 extension.")
    if not path.is_file() or path.stat().st_size <= 0:
        raise ExportValidationError("Final MP4 is missing or empty.")
    executable = shutil.which(ffprobe_bin)
    if not executable:
        raise ExportValidationError("ffprobe is required to validate the final MP4.")
    command = [
        executable, "-v", "error",
        "-show_entries", "format=duration:stream=codec_type,width,height",
        "-of", "json", str(path),
    ]
    try:
        result = subprocess.run(command, check=True, capture_output=True, text=True, timeout=60)
        metadata = json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
        raise ExportValidationError(f"ffprobe could not read the final MP4: {type(exc).__name__}") from exc

    streams = metadata.get("streams")
    if not isinstance(streams, list):
        raise ExportValidationError("MP4 has no readable stream metadata.")
    video_streams = [item for item in streams if isinstance(item, dict) and item.get("codec_type") == "video"]
    audio_streams = [item for item in streams if isinstance(item, dict) and item.get("codec_type") == "audio"]
    if not video_streams:
        raise ExportValidationError("MP4 does not contain a video stream.")
    if require_audio and not audio_streams:
        raise ExportValidationError("MP4 does not contain the required narration/audio stream.")

    video = video_streams[0]
    width, height = video.get("width"), video.get("height")
    if not isinstance(width, int) or not isinstance(height, int) or width <= 0 or height <= 0:
        raise ExportValidationError("MP4 video dimensions are missing or invalid.")
    if expected_width is not None and width != expected_width:
        raise ExportValidationError(f"Unexpected export width: expected {expected_width}, got {width}.")
    if expected_height is not None and height != expected_height:
        raise ExportValidationError(f"Unexpected export height: expected {expected_height}, got {height}.")

    try:
        duration = float(metadata.get("format", {}).get("duration"))
    except (TypeError, ValueError):
        duration = 0.0
    if not math.isfinite(duration) or duration <= 0:
        raise ExportValidationError("MP4 duration is missing or invalid.")

    return {
        "valid": True,
        "path": str(path),
        "size_bytes": path.stat().st_size,
        "duration_seconds": duration,
        "width": width,
        "height": height,
        "has_audio": bool(audio_streams),
    }
