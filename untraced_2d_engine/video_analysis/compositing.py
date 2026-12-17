"""Fail-closed frame compositing and source-audio mux for 2D Reel replacement.

The caller must supply one source frame, segmentation mask and transparent
replacement render per output frame, plus a reviewed clean background plate.
This module does not invent unseen background pixels or synthesize dialogue.
"""
from __future__ import annotations

import math
import shutil
import subprocess
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image


class CompositingError(RuntimeError):
    """Replacement frames cannot be safely composited or muxed."""


def _ordered_images(directory: str | Path, label: str) -> list[Path]:
    root = Path(directory).expanduser().resolve()
    if not root.is_dir():
        raise CompositingError(f"{label} directory does not exist: {root}")
    files = sorted(
        path for path in root.iterdir()
        if path.is_file() and path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}
    )
    if not files:
        raise CompositingError(f"{label} directory contains no image frames")
    return files


def composite_replacement_frames(
    source_frames: str | Path,
    mask_frames: str | Path,
    background_plate: str | Path,
    replacement_frames: str | Path,
    output_dir: str | Path,
    *,
    foreground_threshold: float = 0.25,
) -> dict[str, Any]:
    """Replace the masked source person with transparent 2D rig frames.

    All four inputs must be frame-aligned and have identical dimensions. Where
    the source person mask covers a pixel, the clean plate must have an opaque
    pixel; otherwise the function fails closed rather than leaking the source
    actor or filling the hole with fabricated content.
    """
    if not math.isfinite(foreground_threshold) or not 0.0 <= foreground_threshold <= 1.0:
        raise CompositingError("foreground_threshold must be between 0 and 1")
    sources = _ordered_images(source_frames, "source frame")
    masks = _ordered_images(mask_frames, "person mask")
    replacements = _ordered_images(replacement_frames, "replacement frame")
    if not (len(sources) == len(masks) == len(replacements)):
        raise CompositingError(
            f"frame count mismatch: source={len(sources)}, masks={len(masks)}, replacement={len(replacements)}"
        )
    plate_path = Path(background_plate).expanduser().resolve()
    if not plate_path.is_file():
        raise CompositingError("clean background plate does not exist")
    with Image.open(plate_path) as image:
        plate = np.asarray(image.convert("RGBA"), dtype=np.uint8)
    height, width = plate.shape[:2]
    output = Path(output_dir).expanduser().resolve()
    output.mkdir(parents=True, exist_ok=True)
    rendered = []
    for index, (source_path, mask_path, replacement_path) in enumerate(zip(sources, masks, replacements), start=1):
        try:
            with Image.open(source_path) as image:
                source = np.asarray(image.convert("RGB"), dtype=np.uint8)
            with Image.open(mask_path) as image:
                mask = np.asarray(image.convert("L"), dtype=np.uint8)
            with Image.open(replacement_path) as image:
                replacement = image.convert("RGBA")
        except OSError as exc:
            raise CompositingError(f"could not decode aligned frame {index}: {exc}") from exc
        if source.shape[:2] != (height, width) or mask.shape != (height, width) or replacement.size != (width, height):
            raise CompositingError(f"frame {index} dimensions do not match the clean plate")
        alpha = mask.astype(np.float32) / 255.0
        foreground = alpha > foreground_threshold
        uncovered = foreground & (plate[:, :, 3] < 250)
        if np.any(uncovered):
            count = int(np.count_nonzero(uncovered))
            raise CompositingError(
                f"clean plate has {count} uncovered foreground pixels in frame {index}; repair background before replacement"
            )
        clean_background = (
            source.astype(np.float32) * (1.0 - alpha[:, :, None]) +
            plate[:, :, :3].astype(np.float32) * alpha[:, :, None]
        )
        base = Image.fromarray(np.clip(np.rint(clean_background), 0, 255).astype(np.uint8), "RGB").convert("RGBA")
        base.alpha_composite(replacement)
        target = output / f"replacement_{index:06d}.png"
        base.save(target, format="PNG")
        rendered.append(str(target))
    return {
        "frame_count": len(rendered),
        "width": width,
        "height": height,
        "frames": rendered,
        "source_actor_removed_within_supplied_masks": True,
        "mask_quality_verified": False,
        "background_holes": 0,
        "audio_included": False,
    }


def mux_original_audio(
    frame_directory: str | Path,
    source_video: str | Path,
    output_video: str | Path,
    *,
    fps: float,
    duration_seconds: float,
) -> dict[str, Any]:
    """Encode replacement PNG frames and carry the source video's audio track."""
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise CompositingError("FFmpeg and ffprobe are required to mux the source audio")
    if not math.isfinite(fps) or not 1.0 <= fps <= 60.0:
        raise CompositingError("fps must be between 1 and 60")
    if not math.isfinite(duration_seconds) or duration_seconds <= 0:
        raise CompositingError("duration_seconds must be positive")
    frame_root = Path(frame_directory).expanduser().resolve()
    source = Path(source_video).expanduser().resolve()
    output = Path(output_video).expanduser().resolve()
    if not source.is_file() or source.stat().st_size == 0:
        raise CompositingError("source video is missing or empty")
    if not (frame_root / "replacement_000001.png").is_file():
        raise CompositingError("replacement frame sequence is missing")
    output.parent.mkdir(parents=True, exist_ok=True)
    command = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-framerate", f"{fps:.6f}", "-i", str(frame_root / "replacement_%06d.png"),
        "-i", str(source), "-map", "0:v:0", "-map", "1:a?",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
        "-t", f"{duration_seconds:.6f}", "-movflags", "+faststart", str(output),
    ]
    try:
        subprocess.run(command, check=True, capture_output=True, text=True)
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", str(output)],
            check=True, capture_output=True, text=True,
        )
        actual_duration = float(probe.stdout.strip())
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        detail = getattr(exc, "stderr", "") or str(exc)
        raise CompositingError(f"FFmpeg replacement mux failed: {detail[-1600:]}") from exc
    if not output.is_file() or output.stat().st_size == 0 or abs(actual_duration - duration_seconds) > 0.12:
        raise CompositingError("final MP4 failed output or duration verification")
    return {
        "output_video": str(output),
        "duration_seconds": actual_duration,
        "fps": fps,
        "audio_source": str(source),
        "audio_policy": "source audio track carried; dialogue is not separated or regenerated",
    }


def compose_replacement_video(
    source_frames: str | Path,
    mask_frames: str | Path,
    background_plate: str | Path,
    replacement_frames: str | Path,
    source_video: str | Path,
    output_video: str | Path,
    *,
    fps: float,
    duration_seconds: float,
    output_frames_dir: str | Path,
    require_vertical_9_16: bool = True,
) -> dict[str, Any]:
    """Run frame compositing then mux the original source audio into the MP4.

    The caller remains responsible for generating temporally aligned full-rate
    masks and replacement rig frames. This orchestrator refuses a non-vertical
    render when require_vertical_9_16 is enabled.
    """
    composed = composite_replacement_frames(
        source_frames, mask_frames, background_plate, replacement_frames,
        output_frames_dir,
    )
    width, height = int(composed["width"]), int(composed["height"])
    if require_vertical_9_16 and abs((width / height) - (9 / 16)) > 0.002:
        raise CompositingError(
            f"replacement output must be vertical 9:16; received {width}x{height}"
        )
    muxed = mux_original_audio(
        output_frames_dir, source_video, output_video,
        fps=fps, duration_seconds=duration_seconds,
    )
    return {
        "output_video": muxed["output_video"],
        "duration_seconds": muxed["duration_seconds"],
        "fps": muxed["fps"],
        "width": width,
        "height": height,
        "aspect_ratio": "9:16" if abs((width / height) - (9 / 16)) <= 0.002 else f"{width}:{height}",
        "frame_count": composed["frame_count"],
        "audio_policy": muxed["audio_policy"],
        "mask_quality_verified": False,
        "background_coverage_verified_for_masked_pixels": True,
        "dialogue_regenerated": False,
    }
