"""Dense source-video pose analysis that feeds the existing rig retargeter."""
from __future__ import annotations

import json
import math
import shutil
import subprocess
from pathlib import Path
from typing import Any

from .pose_estimation import PoseExtractionError, extract_pose_sequence
from .retarget import PoseRetargetError, retarget_pose_sequence, retarget_pose_to_character_rig
from .segmentation import SegmentationError, segment_person_sequence
from .background_reconstruction import BackgroundReconstructionError, reconstruct_background_plate


class PosePipelineError(RuntimeError):
    """Source video could not be converted into trustworthy rig motion."""


def analyze_video_to_rig_motion(
    source: str | Path,
    output_dir: str | Path,
    *,
    sample_fps: float = 8.0,
    target_width: int = 1080,
    target_height: int = 1920,
    min_visibility: float = 0.55,
    pose_detector: Any | None = None,
    person_segmenter: Any | None = None,
    character_rig: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Extract timestamped frames, estimate full-body pose and retarget to rig keys.

    Uses FFmpeg and the optional local MediaPipe Pose model. Sampling is bounded
    to 8 fps by default to keep CPU work finite. It fails closed on missing pose
    data and writes the motion JSON only after every sampled frame is valid.
    """
    source_path = Path(source).expanduser().resolve()
    if not source_path.is_file() or source_path.stat().st_size == 0:
        raise PosePipelineError(f"source video missing or empty: {source_path}")
    if not math.isfinite(sample_fps) or not 1.0 <= sample_fps <= 15.0:
        raise PosePipelineError("sample_fps must be between 1 and 15")
    if target_width <= 0 or target_height <= 0:
        raise PosePipelineError("target canvas dimensions must be positive")
    if not shutil.which("ffprobe") or not shutil.which("ffmpeg"):
        raise PosePipelineError("FFmpeg and ffprobe are required for source pose analysis")

    def run(command: list[str]) -> subprocess.CompletedProcess[str]:
        try:
            return subprocess.run(command, check=True, capture_output=True, text=True)
        except (FileNotFoundError, subprocess.CalledProcessError) as exc:
            detail = getattr(exc, "stderr", "") or str(exc)
            raise PosePipelineError(f"{command[0]} failed: {detail[-1800:]}") from exc

    probe = run([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", str(source_path),
    ])
    try:
        duration = float(probe.stdout.strip())
    except (TypeError, ValueError) as exc:
        raise PosePipelineError("ffprobe returned an invalid source duration") from exc
    if not math.isfinite(duration) or duration <= 0:
        raise PosePipelineError("source duration must be positive")

    interval = 1.0 / sample_fps
    times = []
    cursor = 0.0
    while cursor < duration:
        times.append(round(cursor, 6))
        cursor += interval
    if len(times) < 2:
        times = [0.0, round(max(0.001, duration - 0.001), 6)]
    if len(times) > 9000:
        raise PosePipelineError("source is too long for bounded pose extraction")

    root = Path(output_dir).expanduser().resolve()
    frames_dir = root / "pose_frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for index, timestamp in enumerate(times):
        frame_path = frames_dir / f"pose_{index:06d}.jpg"
        run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-ss", f"{timestamp:.6f}", "-i", str(source_path),
            "-frames:v", "1", "-q:v", "3", str(frame_path),
        ])
        if not frame_path.is_file() or frame_path.stat().st_size == 0:
            raise PosePipelineError(f"could not extract frame {index} at {timestamp:.3f}s")
        paths.append(frame_path)

    try:
        measured = extract_pose_sequence(
            paths, times, pose_detector=pose_detector, min_visibility=min_visibility
        )
        motion = (
            retarget_pose_to_character_rig(
                measured, character_rig, target_width=target_width,
                target_height=target_height, min_visibility=min_visibility,
            )
            if character_rig is not None else
            retarget_pose_sequence(
                measured, target_width=target_width, target_height=target_height,
                min_visibility=min_visibility,
            )
        )
        mask_paths = segment_person_sequence(
            paths, root / "person_masks", segmenter=person_segmenter
        )
        background = reconstruct_background_plate(paths, mask_paths, root / "background")
    except (PoseExtractionError, PoseRetargetError, SegmentationError, BackgroundReconstructionError) as exc:
        raise PosePipelineError(str(exc)) from exc

    motion["background_reconstruction"] = background
    motion["person_segmentation"] = {
        "mask_paths": mask_paths, "mask_count": len(mask_paths),
        "format": "soft grayscale alpha PNG", "temporal_stabilization": False,
        "background_reconstruction": True,
    }
    motion["source_video"] = {
        "filename": source_path.name,
        "duration_seconds": round(duration, 6),
        "sample_fps": sample_fps,
        "sample_count": len(paths),
    }
    motion["limitations"].extend([
        "Pose sampling is sparse and does not provide temporal identity tracking.",
        "Person alpha masks are per-frame estimates; no temporal stabilization or source-person removal is performed.",
        "Background plate reconstruction uses only unmasked pixels observed in samples; never-observed pixels remain transparent.",
        "Without character_rig, motion is generic and is not bound to production assets.",
        "With character_rig, eight limb pivots are validated and motion is bound to authored part IDs; visual pivot alignment still requires review.",
    ])
    manifest = root / "source_pose_motion.json"
    temporary = manifest.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(motion, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(manifest)
    motion["manifest_path"] = str(manifest)
    return motion
