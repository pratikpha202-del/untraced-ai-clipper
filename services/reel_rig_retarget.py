"""Apply tracked root motion to pre-rendered transparent 2D rig frames.

The rig renderer must provide one already-articulated/lip-synced transparent PNG
per source frame. This module retargets its root position, scale and body lean
from pose targets; it does not synthesize walking cycles or limb articulation.
"""
from __future__ import annotations

import json
from pathlib import Path

from PIL import Image


class RigRetargetError(RuntimeError):
    pass


def retarget_rig_frames(
    pose_targets_json: str,
    animated_frames_dir: str,
    output_dir: str,
    *,
    canvas_width: int,
    canvas_height: int,
) -> dict:
    """Transform per-frame RGBA rig renders onto the source actor's tracked torso."""
    if canvas_width < 2 or canvas_height < 2:
        raise ValueError("Canvas dimensions must be at least 2x2.")
    pose_path = Path(pose_targets_json).expanduser().resolve()
    source_dir = Path(animated_frames_dir).expanduser().resolve()
    destination = Path(output_dir).expanduser().resolve()
    if not pose_path.is_file() or not source_dir.is_dir():
        raise RigRetargetError("Pose targets and animated rig-frame directory are required.")
    try:
        data = json.loads(pose_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RigRetargetError("Pose-target JSON is unreadable.") from exc
    targets = data.get("targets")
    if not isinstance(targets, list) or not targets:
        raise RigRetargetError("Pose-target sequence is empty.")
    fps = int(data.get("fps", 0))
    if not 1 <= fps <= 60:
        raise RigRetargetError("Pose-target FPS must be between 1 and 60.")
    expected = [f"frame_{i:06d}.png" for i in range(1, len(targets) + 1)]
    actual = sorted(p.name for p in source_dir.glob("frame_*.png"))
    if actual != expected:
        raise RigRetargetError("Animated rig frames must be contiguous and match pose-target count.")

    destination.mkdir(parents=True, exist_ok=True)
    for index, target in enumerate(targets, start=1):
        if not isinstance(target, dict) or not target.get("visible"):
            raise RigRetargetError(f"Pose is not confidently visible at frame {index}; refusing guessed placement.")
        try:
            cx, cy = float(target["center_x"]), float(target["center_y"])
            scale = float(target["scale"])
            rotation = float(target["rotation_degrees"])
            confidence = float(target["confidence"])
        except (KeyError, TypeError, ValueError) as exc:
            raise RigRetargetError(f"Pose target {index} is incomplete.") from exc
        if not all(map(lambda v: v == v and abs(v) != float("inf"), (cx, cy, scale, rotation, confidence))):
            raise RigRetargetError(f"Pose target {index} contains non-finite values.")
        if not (0 <= cx <= 1 and 0 <= cy <= 1 and 0.45 <= scale <= 2.5 and confidence >= 0.35):
            raise RigRetargetError(f"Pose target {index} is outside safe retargeting bounds.")

        source = source_dir / expected[index - 1]
        with Image.open(source) as opened:
            rig = opened.convert("RGBA")
        # Remove unused transparent margins so scale is based on the actual
        # character silhouette, not the source PNG canvas dimensions.
        bounds = rig.getchannel("A").getbbox()
        if bounds is None:
            raise RigRetargetError(f"Character frame {index} is fully transparent.")
        rig = rig.crop(bounds)
        width = max(1, round(rig.width * scale))
        height = max(1, round(rig.height * scale))
        rig = rig.resize((width, height), Image.Resampling.LANCZOS)
        rig = rig.rotate(-rotation, resample=Image.Resampling.BICUBIC, expand=True)
        canvas = Image.new("RGBA", (canvas_width, canvas_height), (0, 0, 0, 0))
        # Pose anchor is the torso centre; place it slightly above the full-body
        # silhouette centre so head and legs extend naturally around that point.
        x = round(cx * canvas_width - rig.width / 2)
        y = round(cy * canvas_height - rig.height * 0.42)
        canvas.alpha_composite(rig, (x, y))
        canvas.save(destination / expected[index - 1], format="PNG")

    return {
        "fps": fps,
        "frame_count": len(targets),
        "output_dir": str(destination),
        "retargeting": "tracked_root_translation_scale_and_body_lean",
        "articulation_source": "pre_rendered_rig_frames",
    }
