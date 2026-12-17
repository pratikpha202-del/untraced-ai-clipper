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


def retarget_pose_to_character_rig(
    frames: list[dict[str, Any]], character: dict[str, Any], *,
    target_width: int = 1080, target_height: int = 1920,
    min_visibility: float = 0.55,
) -> dict[str, Any]:
    """Bind measured source motion to a validated authored 16-part rig.

    Limb rotations are converted from source-world angles into parent-local
    deltas, then offset from the rig's authored bind rotations. Root translation
    and relative torso scale are emitted as renderer keyframes. The function
    deliberately refuses incomplete rigs or limb parts without explicit pivots.
    """
    if not isinstance(character, dict) or character.get("identity_lock") is not True:
        raise PoseRetargetError("character rig must be identity-locked")
    rig = character.get("rig")
    if not isinstance(rig, list) or not rig:
        raise PoseRetargetError("character rig must contain authored parts")
    parts: dict[str, dict[str, Any]] = {}
    for entry in rig:
        if not isinstance(entry, dict):
            raise PoseRetargetError("every character rig part must be an object")
        part_id = str(entry.get("id", "")).strip()
        if not part_id or part_id in parts:
            raise PoseRetargetError("character rig part IDs must be unique and non-empty")
        parts[part_id] = entry
    required = {
        "head", "torso", "left_upper_arm", "left_lower_arm", "left_hand",
        "right_upper_arm", "right_lower_arm", "right_hand",
        "left_upper_leg", "left_lower_leg", "left_foot",
        "right_upper_leg", "right_lower_leg", "right_foot", "eyes", "mouth",
    }
    missing = sorted(required - set(parts))
    if missing:
        raise PoseRetargetError("character rig is missing required 16-part IDs: " + ", ".join(missing))
    for part_id, entry in parts.items():
        if not str(entry.get("asset", "")).strip():
            raise PoseRetargetError(f"rig part {part_id} has no authored transparent asset")
    expected_parents = {
        "head": "torso", "eyes": "head", "mouth": "head",
        "left_upper_arm": "torso", "left_lower_arm": "left_upper_arm", "left_hand": "left_lower_arm",
        "right_upper_arm": "torso", "right_lower_arm": "right_upper_arm", "right_hand": "right_lower_arm",
        "left_upper_leg": "torso", "left_lower_leg": "left_upper_leg", "left_foot": "left_lower_leg",
        "right_upper_leg": "torso", "right_lower_leg": "right_upper_leg", "right_foot": "right_lower_leg",
    }
    for part_id, expected_parent in expected_parents.items():
        actual_parent = str(parts[part_id].get("parent", "")).strip()
        if actual_parent != expected_parent:
            raise PoseRetargetError(
                f"rig hierarchy mismatch: {part_id} must have parent {expected_parent}"
            )
    limb_ids = sorted(_DEFAULT_PARTS)
    for part_id in limb_ids:
        pivot = parts[part_id].get("pivot")
        if not isinstance(pivot, (list, tuple)) or len(pivot) != 2:
            raise PoseRetargetError(f"rig part {part_id} requires an authored [x, y] pivot")
        try:
            px, py = float(pivot[0]), float(pivot[1])
            bind = float(parts[part_id].get("rotation", 0))
        except (TypeError, ValueError) as exc:
            raise PoseRetargetError(f"rig part {part_id} has an invalid pivot or bind rotation") from exc
        if not all(math.isfinite(v) for v in (px, py, bind)) or px < 0 or py < 0:
            raise PoseRetargetError(f"rig part {part_id} has an invalid pivot or bind rotation")

    measured = []
    previous = -1.0
    for index, frame in enumerate(frames):
        if not isinstance(frame, dict) or not isinstance(frame.get("landmarks"), dict):
            raise PoseRetargetError(f"frame {index} must contain landmarks")
        try:
            timestamp = float(frame["time"])
        except (KeyError, TypeError, ValueError) as exc:
            raise PoseRetargetError(f"frame {index} has an invalid timestamp") from exc
        if not math.isfinite(timestamp) or timestamp < 0 or timestamp <= previous:
            raise PoseRetargetError("frame timestamps must be finite, non-negative and strictly increasing")
        previous = timestamp
        lm = frame["landmarks"]
        names = _REQUIRED | {"left_shoulder", "right_shoulder", "left_hip", "right_hip"}
        pts = {name: _point(lm, name, min_visibility) for name in names}
        shoulder = ((pts["left_shoulder"][0] + pts["right_shoulder"][0]) / 2,
                    (pts["left_shoulder"][1] + pts["right_shoulder"][1]) / 2)
        hip = ((pts["left_hip"][0] + pts["right_hip"][0]) / 2,
               (pts["left_hip"][1] + pts["right_hip"][1]) / 2)
        torso_len = math.dist(shoulder, hip)
        if torso_len < 1e-4:
            raise PoseRetargetError("pose torso landmarks are too close to retarget")
        torso_angle = _segment_rotation(shoulder, hip)
        center = ((shoulder[0] + hip[0]) / 2, (shoulder[1] + hip[1]) / 2)
        angles = {part: _segment_rotation(pts[start], pts[end])
                  for part, (start, end) in _DEFAULT_PARTS.items()}
        local_angles = {}
        for side in ("left", "right"):
            for limb, parent in (("upper_arm", None), ("lower_arm", "upper_arm"),
                                 ("upper_leg", None), ("lower_leg", "upper_leg")):
                part_id = f"{side}_{limb}"
                world_angle = angles[part_id]
                parent_angle = torso_angle if parent is None else angles[f"{side}_{parent}"]
                local_angles[part_id] = world_angle - parent_angle
        measured.append({
            "time": timestamp, "x": center[0] * target_width,
            "y": center[1] * target_height, "torso_len": torso_len,
            "local_angles": local_angles,
        })

    first = measured[0]
    root_keys = []
    motion = {part_id: {"keyframes": []} for part_id in limb_ids}
    for frame in measured:
        root_keys.append({
            "time": round(frame["time"], 6),
            "x": round(frame["x"], 3), "y": round(frame["y"], 3),
            "scale": round(frame["torso_len"] / first["torso_len"], 5),
        })
        for part_id in limb_ids:
            delta = frame["local_angles"][part_id] - first["local_angles"][part_id]
            bind = float(parts[part_id].get("rotation", 0))
            motion[part_id]["keyframes"].append({
                "time": round(frame["time"], 6),
                "rotation": round(bind + delta, 3),
            })
    return {
        "character_id": str(character.get("character_id") or ""),
        "sprite": {
            "x": round(first["x"], 3), "y": round(first["y"], 3),
            "keyframes": root_keys, "part_motion": motion,
            "easing": "linear",
        },
        "rig_binding": {
            "part_ids": sorted(parts), "limb_pivots_validated": limb_ids,
            "root_anchor": "torso_center", "rotation_space": "parent_local",
            "scale_reference": "first_valid_source_frame",
        },
        "limitations": [
            "Only root position/scale and eight limb rotations are retargeted; hands, feet, head, eyes and mouth remain authored/static.",
            "Rig pivots are checked for presence and non-negative coordinates, but their visual alignment still requires a rendered review.",
            "Occlusion order, limb-length IK, temporal identity tracking and per-frame compositing are not solved by this adapter.",
        ],
    }
