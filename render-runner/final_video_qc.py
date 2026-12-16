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

from untraced_2d_engine.engine import _ffmpeg_subprocess_env


class FinalVideoQCError(RuntimeError):
    """A rendered MP4 failed a required technical quality check."""


_EXPECTED_ASPECTS = {"9:16": 9 / 16, "16:9": 16 / 9, "4:5": 4 / 5}


def _run_json(command: list[str]) -> dict[str, Any]:
    result = subprocess.run(command, check=True, capture_output=True, text=True, env=_ffmpeg_subprocess_env())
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
    audio_streams = [item for item in streams if item.get("codec_type") == "audio"]
    audio = audio_streams[0] if audio_streams else None
    if not video:
        raise FinalVideoQCError("Final MP4 has no video stream.")
    if not audio:
        raise FinalVideoQCError("Final MP4 has no narration/audio stream.")
    if len(audio_streams) != 1:
        raise FinalVideoQCError(
            "Final MP4 must contain exactly one mastered audio stream; found "
            + str(len(audio_streams)) + ". Possible duplicate narration/audio tracks."
        )
    width = int(video.get("width") or 0)
    height = int(video.get("height") or 0)
    ratio = width / height
    expected = _EXPECTED_ASPECTS[aspect]
    if abs(ratio - expected) / expected > 0.025:
        raise FinalVideoQCError(
            f"Final MP4 aspect mismatch: expected {aspect}, received {width}x{height}."
        )
    minimum_dimensions = {"16:9": (1920, 1080), "9:16": (1080, 1920), "4:5": (1080, 1350)}
    minimum_width, minimum_height = minimum_dimensions[aspect]
    if width < minimum_width or height < minimum_height:
        raise FinalVideoQCError(
            f"Final MP4 resolution is below the {aspect} delivery target "
            f"{minimum_width}x{minimum_height}; received {width}x{height}."
        )
    duration = _seconds(report.get("format", {}).get("duration"), "MP4 duration")
    video_duration = _stream_duration(video, duration, "video stream duration")
    audio_duration = _stream_duration(audio, duration, "audio stream duration")
    if abs(video_duration - audio_duration) > max(0.75, duration * 0.003):
        raise FinalVideoQCError("Audio and video durations differ beyond the safe tolerance; possible clipped narration or padded video.")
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
        "audio_stream_count": len(audio_streams),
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

    # A uniform black strip touching an output edge is a common uncropped
    # pillar/letterbox artifact. Check only a narrow edge band and compare it
    # with the adjacent image so intentional dark scenes are not rejected.
    band_x = max(6, round(width * 0.025))
    band_y = max(6, round(height * 0.025))
    edge_bars = []
    for edge, crop_box, inner_box in (
        ("left", (0, 0, band_x, height), (band_x, 0, min(width, band_x * 3), height)),
        ("right", (width - band_x, 0, width, height), (max(0, width - band_x * 3), 0, width - band_x, height)),
        ("top", (0, 0, width, band_y), (0, band_y, width, min(height, band_y * 3))),
        ("bottom", (0, height - band_y, width, height), (0, max(0, height - band_y * 3), width, height - band_y)),
    ):
        edge = gray.crop(crop_box)
        inner = gray.crop(inner_box)
        edge_stats = ImageStat.Stat(edge)
        inner_stats = ImageStat.Stat(inner)
        edge_mean = float(edge_stats.mean[0])
        edge_std = float(edge_stats.stddev[0])
        inner_std = float(inner_stats.stddev[0])
        if edge_mean <= 1.5 and edge_std <= 1.0 and inner_std >= 6.0:
            edge_bars.append(edge)
    if edge_bars:
        raise FinalVideoQCError(
            f"Sampled frame at {timestamp:.2f}s contains a solid black edge bar; crop/aspect framing must be fixed."
        )
    return {
        "timestamp_seconds": round(timestamp, 3),
        "mean_luma": round(mean, 2),
        "luma_stddev": round(deviation, 2),
        "edge_bar_check": "passed",
    }


def compare_temporal_frames(previous: bytes, current: bytes, timestamp: float) -> dict[str, Any]:
    """Measure coarse frame-to-frame change; this screens freezes, not semantics."""
    if not previous or not current:
        raise FinalVideoQCError(f"Could not compare temporal frames at {timestamp:.2f}s.")
    try:
        with Image.open(BytesIO(previous)) as first_source:
            first_source.load()
            first = first_source.convert("L").resize((64, 64), Image.Resampling.BILINEAR)
        with Image.open(BytesIO(current)) as second_source:
            second_source.load()
            second = second_source.convert("L").resize((64, 64), Image.Resampling.BILINEAR)
    except Exception as exc:
        raise FinalVideoQCError(f"Temporal sample at {timestamp:.2f}s is unreadable.") from exc
    if first.size != second.size:
        raise FinalVideoQCError("Temporal sample dimensions changed unexpectedly.")
    difference = ImageChops.difference(first, second)
    mean_delta = float(ImageStat.Stat(difference).mean[0]) / 255.0
    changed = sum(1 for value in difference.getdata() if value >= 8)
    changed_ratio = changed / (64 * 64)
    return {
        "timestamp_seconds": round(timestamp, 3),
        "mean_pixel_delta": round(mean_delta, 5),
        "changed_pixel_ratio": round(changed_ratio, 5),
        "near_duplicate": mean_delta < 0.003 and changed_ratio < 0.005,
    }


def summarize_temporal_motion(comparisons: list[dict[str, Any]]) -> dict[str, Any]:
    """Flag an almost unchanged sampled timeline for human review, never auto-pass it."""
    if not isinstance(comparisons, list) or len(comparisons) < 2:
        raise FinalVideoQCError("Temporal motion screening requires at least three sampled frames.")
    repeated = sum(1 for item in comparisons if item.get("near_duplicate") is True)
    total = len(comparisons)
    frozen_like = repeated >= total - 1
    return {
        "status": "possible_freeze_or_static_hold" if frozen_like else "motion_detected",
        "comparison_count": total,
        "near_duplicate_pairs": repeated,
        "motion_detected_pairs": total - repeated,
        "visual_review_required": True,
        "note": "Pixel-change screening only; it cannot assess identity, anatomy, scene accuracy, lip-sync or artistic quality.",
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
    frame_bytes = []
    for timestamp in timestamps:
        result = subprocess.run(
            [
                ffmpeg, "-hide_banner", "-loglevel", "error", "-ss",
                f"{timestamp:.3f}", "-i", str(path), "-frames:v", "1",
                "-f", "image2pipe", "-vcodec", "png", "pipe:1",
            ],
            check=True, capture_output=True, env=_ffmpeg_subprocess_env(),
        )
        samples.append(inspect_frame_bytes(result.stdout, timestamp))
        frame_bytes.append(result.stdout)
    if len(samples) < 3:
        raise FinalVideoQCError("Final MP4 did not provide at least two distinct QC sample points.")
    comparisons = [
        compare_temporal_frames(frame_bytes[index - 1], frame_bytes[index], timestamps[index])
        for index in range(1, len(frame_bytes))
    ]
    temporal_motion = summarize_temporal_motion(comparisons)
    if temporal_motion["status"] == "possible_freeze_or_static_hold":
        raise FinalVideoQCError(
            "Final MP4 failed visual-motion QC: sampled frames are effectively frozen. "
            "Regenerate scene visuals/camera motion before delivery."
        )
    return {
        "status": "passed",
        "scope": "technical_mp4_integrity_and_temporal_motion_screen",
        "vision_review": "not_performed",
        "temporal_motion": temporal_motion,
        "temporal_comparisons": comparisons,
        "visual_review_required": True,
        **media,
        "sampled_frames": samples,
        "sample_count": len(samples),
        "file_size_bytes": path.stat().st_size,
    }
