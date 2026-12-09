"""Independent technical QC gate for rendered UNTRACED MP4 deliverables.

This is a deterministic media-integrity check, not a substitute for human or
vision-model review of character identity and artistic quality.
"""
from __future__ import annotations

import json
import subprocess
from fractions import Fraction
from io import BytesIO
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, ImageStat


class FinalVideoQCError(RuntimeError):
    """A rendered MP4 failed a required technical quality check."""


_EXPECTED_ASPECTS = {"9:16": 9 / 16, "16:9": 16 / 9, "4:5": 4 / 5}


def _run_json(command: list[str]) -> dict[str, Any]:
    result = subprocess.run(command, check=True, capture_output=True, text=True)
    try:
        value = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise FinalVideoQCError("ffprobe returned invalid JSON.") from exc
    if not isinstance(value, dict):
        raise FinalVideoQCError("ffprobe returned an invalid media report.")
    return value


def _seconds(value: Any, label: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise FinalVideoQCError(f"{label} is missing or invalid.") from exc
    if number <= 0 or number != number or number == float("inf"):
        raise FinalVideoQCError(f"{label} must be a finite positive number.")
    return number


def _stream_duration(stream: dict[str, Any], fallback: float, label: str) -> float:
    value = stream.get("duration")
    if value in (None, "", "N/A", "n/a"):
        return fallback
    return _seconds(value, label)


def validate_probe_report(report: dict[str, Any], aspect: str) -> dict[str, Any]:
    """Validate streams, dimensions, duration and audio presence from ffprobe JSON."""
    if aspect not in _EXPECTED_ASPECTS:
        raise FinalVideoQCError("Unsupported final video aspect: " + str(aspect))
    streams = report.get("streams")
    if not isinstance(streams, list):
        raise FinalVideoQCError("MP4 has no readable stream list.")
    video = next((item for item in streams if item.get("codec_type") == "video"), None)
    audio = next((item for item in streams if item.get("codec_type") == "audio"), None)
    if not video:
        raise FinalVideoQCError("Final MP4 has no video stream.")
    if not audio:
        raise FinalVideoQCError("Final MP4 has no narration/audio stream.")
    width = int(video.get("width") or 0)
    height = int(video.get("height") or 0)
    if width < 320 or height < 320:
        raise FinalVideoQCError("Final MP4 resolution is below the minimum 320-pixel dimension.")
    ratio = width / height
    expected = _EXPECTED_ASPECTS[aspect]
    if abs(ratio - expected) / expected > 0.025:
        raise FinalVideoQCError(
            f"Final MP4 aspect mismatch: expected {aspect}, received {width}x{height}."
        )
    duration = _seconds(report.get("format", {}).get("duration"), "MP4 duration")
    video_duration = _stream_duration(video, duration, "video stream duration")
    audio_duration = _stream_duration(audio, duration, "audio stream duration")
    if abs(video_duration - audio_duration) > max(3.0, duration * 0.08):
        raise FinalVideoQCError("Audio and video durations differ beyond the safe tolerance.")
    try:
        fps = float(Fraction(str(video.get("avg_frame_rate") or video.get("r_frame_rate") or "0/1")))
    except (ValueError, ZeroDivisionError):
        fps = 0.0
    if not 1 <= fps <= 60:
        raise FinalVideoQCError("Final MP4 frame rate is missing or outside 1–60 FPS.")
    return {
        "duration_seconds": round(duration, 3),
        "video_duration_seconds": round(video_duration, 3),
        "audio_duration_seconds": round(audio_duration, 3),
        "width": width,
        "height": height,
        "aspect": aspect,
        "fps": round(fps, 3),
        "video_codec": str(video.get("codec_name") or "unknown"),
        "audio_codec": str(audio.get("codec_name") or "unknown"),
    }


def inspect_frame_bytes(data: bytes, timestamp: float) -> dict[str, Any]:
    """Reject missing or effectively all-black sampled frames."""
    if not data:
        raise FinalVideoQCError(f"Could not sample a frame at {timestamp:.2f}s.")
    try:
        with Image.open(BytesIO(data)) as source:
            source.load()
            gray = source.convert("L")
            stats = ImageStat.Stat(gray)
            mean = float(stats.mean[0])
            deviation = float(stats.stddev[0])
            width, height = gray.size
    except Exception as exc:
        raise FinalVideoQCError(f"Sampled frame at {timestamp:.2f}s is unreadable.") from exc
    if width < 320 or height < 320:
        raise FinalVideoQCError(f"Sampled frame at {timestamp:.2f}s has invalid dimensions.")
    if mean <= 0.5 and deviation <= 0.5:
        raise FinalVideoQCError(f"Sampled frame at {timestamp:.2f}s is effectively all black.")
    return {
        "timestamp_seconds": round(timestamp, 3),
        "mean_luma": round(mean, 2),
        "luma_stddev": round(deviation, 2),
    }


def run_final_video_qc(
    video_path: str | Path,
    *,
    aspect: str,
    ffprobe: str = "ffprobe",
    ffmpeg: str = "ffmpeg",
) -> dict[str, Any]:
    """Run pre-delivery MP4 stream and sampled-frame integrity checks."""
    path = Path(video_path).expanduser().resolve()
    if not path.is_file() or path.stat().st_size <= 0:
        raise FinalVideoQCError("Final MP4 is missing or empty.")
    report = _run_json([
        ffprobe, "-v", "error", "-show_streams", "-show_format",
        "-of", "json", str(path),
    ])
    media = validate_probe_report(report, aspect)
    duration = media["duration_seconds"]
    timestamps = sorted({
        min(duration - 0.01, max(0.0, duration * fraction))
        for fraction in (0.02, 0.125, 0.25, 0.375, 0.5, 0.625, 0.75, 0.875, 0.98)
    })
    samples = []
    for timestamp in timestamps:
        result = subprocess.run(
            [
                ffmpeg, "-hide_banner", "-loglevel", "error", "-ss",
                f"{timestamp:.3f}", "-i", str(path), "-frames:v", "1",
                "-f", "image2pipe", "-vcodec", "png", "pipe:1",
            ],
            check=True, capture_output=True,
        )
        samples.append(inspect_frame_bytes(result.stdout, timestamp))
    if len(samples) < 2:
        raise FinalVideoQCError("Final MP4 did not provide at least two distinct QC sample points.")
    return {
        "status": "passed",
        "scope": "technical_mp4_integrity",
        "vision_review": "not_performed",
        **media,
        "sampled_frames": samples,
        "sample_count": len(samples),
        "file_size_bytes": path.stat().st_size,
    }
