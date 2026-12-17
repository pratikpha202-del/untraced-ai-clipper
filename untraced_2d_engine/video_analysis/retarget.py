"""Retarget timestamped source-video pose landmarks onto an authored 2D rig.

Consumes measured landmarks only. It does not perform person detection,
segmentation, background reconstruction, or recover occluded pixels.
"""
from __future__ import annotations
import math
from typing import Any

class PoseRetargetError(ValueError):
    """Source pose data cannot be safely mapped to the target rig."""

_DEFAULT_PARTS = {
    "left_upper_arm": ("left_shoulder", "left_elbow"),
    "left_lower_arm": ("left_elbow", "left_wrist"),
    "right_upper_arm": ("right_shoulder", "right_elbow"),
    "right_lower_arm": ("right_elbow", "right_wrist"),
    "left_upper_leg": ("left_hip", "left_knee"),
    "left_lower_leg": ("left_knee", "left_ankle"),
    "right_upper_leg": ("right_hip", "right_knee"),
    "right_lower_leg": ("right_knee", "right_ankle"),
}
_REQUIRED = {
    "left_shoulder", "right_shoulder", "left_hip", "right_hip",
    "left_elbow", "right_elbow", "left_wrist", "right_wrist",
    "left_knee", "right_knee", "left_ankle", "right_ankle",
}

def _point(landmarks: dict[str, Any], name: str, min_visibility: float) -> tuple[float, float]:
    value = landmarks.get(name)
    if not isinstance(value, dict):
        raise PoseRetargetError(f"missing pose landmark: {name}")
    try:
        x, y = float(value["x"]), float(value["y"])
        visibility = float(value.get("visibility", 1.0))
    except (KeyError, TypeError, ValueError) as exc:
        raise PoseRetargetError(f"invalid pose landmark: {name}") from exc
    if not all(math.isfinite(v) for v in (x, y, visibility)):
        raise PoseRetargetError(f"non-finite pose landmark: {name}")
    if not 0.0 <= x <= 1.0 or not 0.0 <= y <= 1.0:
        raise PoseRetargetError(f"normalized pose landmark outside 0..1: {name}")
    if not 0.0 <= visibility <= 1.0 or visibility < min_visibility:
        raise PoseRetargetError(f"pose landmark confidence too low: {name}")
    return x, y

def _segment_rotation(a: tuple[float, float], b: tuple[float, float]) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    if math.hypot(dx, dy) < 1e-5:
        raise PoseRetargetError("pose contains a zero-length limb segment")
    return round(math.degrees(math.atan2(dx, dy)), 3)

def retarget_pose_sequence(
    frames: list[dict[str, Any]], *, target_width: int = 1080,
    target_height: int = 1920, min_visibility: float = 0.55,
    part_map: dict[str, tuple[str, str]] | None = None,
    root_anchor: str = "torso_center",
) -> dict[str, Any]:
    """Convert named normalized pose landmarks into renderer-shaped motion data."""
    if not isinstance(frames, list) or len(frames) < 2:
        raise PoseRetargetError("at least two timestamped pose frames are required")
    if target_width <= 0 or target_height <= 0:
        raise PoseRetargetError("target canvas dimensions must be positive")
    if not 0.0 <= min_visibility <= 1.0:
        raise PoseRetargetError("min_visibility must be between 0 and 1")
    if root_anchor not in {"torso_center", "hip_center", "shoulder_center"}:
        raise PoseRetargetError("root_anchor must be torso_center, hip_center or shoulder_center")
    mapping = part_map or _DEFAULT_PARTS
    if not isinstance(mapping, dict) or not mapping:
        raise PoseRetargetError("part_map must contain at least one rig part")
    for part, pair in mapping.items():
        if not isinstance(part, str) or not part.strip() or not isinstance(pair, (tuple, list)) or len(pair) != 2:
            raise PoseRetargetError("each part_map entry must map a rig part to two landmark names")
        if pair[0] == pair[1]:
            raise PoseRetargetError(f"rig part {part} maps to the same landmark twice")

    sprite_keys, part_keys = [], {part: [] for part in mapping}
    previous_time = -1.0
    torso_lengths = []
    for index, frame in enumerate(frames):
        if not isinstance(frame, dict) or not isinstance(frame.get("landmarks"), dict):
            raise PoseRetargetError(f"frame {index} must contain a landmarks object")
        try:
            timestamp = float(frame["time"])
        except (KeyError, TypeError, ValueError) as exc:
            raise PoseRetargetError(f"frame {index} has an invalid timestamp") from exc
        if not math.isfinite(timestamp) or timestamp < 0 or timestamp <= previous_time:
            raise PoseRetargetError("frame timestamps must be finite, non-negative and strictly increasing")
        previous_time = timestamp
        landmarks = frame["landmarks"]
        names = _REQUIRED | {name for pair in mapping.values() for name in pair}
        points = {name: _point(landmarks, name, min_visibility) for name in names}
        ls, rs = points["left_shoulder"], points["right_shoulder"]
        lh, rh = points["left_hip"], points["right_hip"]
        shoulder = ((ls[0] + rs[0]) / 2, (ls[1] + rs[1]) / 2)
        hip = ((lh[0] + rh[0]) / 2, (lh[1] + rh[1]) / 2)
        torso = math.dist(shoulder, hip)
        if torso < 1e-4:
            raise PoseRetargetError("pose torso landmarks are too close to retarget")
        torso_lengths.append(torso)
        anchor = ((shoulder[0] + hip[0]) / 2, (shoulder[1] + hip[1]) / 2) if root_anchor == "torso_center" else hip if root_anchor == "hip_center" else shoulder
        sprite_keys.append({"time": round(timestamp, 6),
                            "x": round(anchor[0] * target_width, 3),
                            "y": round(anchor[1] * target_height, 3)})
        for part, (start, end) in mapping.items():
            part_keys[part].append({"time": round(timestamp, 6),
                                    "rotation": _segment_rotation(points[start], points[end])})
    median = sorted(torso_lengths)[len(torso_lengths) // 2]
    return {
        "sprite": {
            "x": sprite_keys[0]["x"], "y": sprite_keys[0]["y"],
            "keyframes": sprite_keys,
            "part_motion": {part: {"keyframes": keys} for part, keys in part_keys.items()},
        },
        "source_pose": {
            "frame_count": len(frames), "start_seconds": sprite_keys[0]["time"],
            "end_seconds": sprite_keys[-1]["time"],
            "median_torso_length_normalized": round(median, 6),
            "target_canvas": {"width": target_width, "height": target_height},
            "min_visibility": min_visibility,
        },
        "limitations": [
            "Requires externally measured, timestamped pose landmarks.",
            "Does not create segmentation masks or remove the source person.",
            "Does not reconstruct background pixels hidden by the source person.",
            "Requires an authored 2D rig with matching part IDs and pivots.",
            "Review limb orientation and occlusion before production rendering.",
        ],
    }
