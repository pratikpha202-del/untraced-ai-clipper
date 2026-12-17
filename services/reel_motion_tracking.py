"""Motion retargeting primitives for full-body 2D Reel character replacement.

The pose detector/tracker supplies normalized landmarks per frame. These helpers
convert the selected person's tracked body into a stable 2D placement/scale/
rotation target for a rig renderer. They do not themselves infer pose or render
a rig; ambiguous/missing tracks must be handled upstream rather than guessed.
"""
from __future__ import annotations

from dataclasses import dataclass
from math import atan2, degrees, hypot
from typing import Iterable


@dataclass(frozen=True)
class MotionTarget:
    frame_index: int
    center_x: float
    center_y: float
    scale: float
    rotation_degrees: float
    confidence: float
    visible: bool


def _point(landmarks: dict, name: str) -> tuple[float, float, float] | None:
    value = landmarks.get(name)
    if not isinstance(value, (list, tuple)) or len(value) < 2:
        return None
    x, y = float(value[0]), float(value[1])
    visibility = float(value[2]) if len(value) > 2 else 1.0
    if not all(map(lambda n: n == n and abs(n) != float("inf"), (x, y, visibility))):
        return None
    return x, y, max(0.0, min(1.0, visibility))


def pose_to_motion_target(frame_index: int, landmarks: dict) -> MotionTarget:
    """Convert normalized shoulder/hip landmarks to a full-body rig anchor.

    Required points: left_shoulder, right_shoulder, left_hip, right_hip.
    Coordinates are normalized to the source frame (0..1). Scale is relative
    to a reference shoulder width of 0.22 frame widths, clamped conservatively.
    """
    names = ("left_shoulder", "right_shoulder", "left_hip", "right_hip")
    points = {name: _point(landmarks, name) for name in names}
    if any(points[name] is None for name in names):
        return MotionTarget(frame_index, 0.5, 0.5, 1.0, 0.0, 0.0, False)
    ls, rs, lh, rh = (points[name] for name in names)
    assert ls and rs and lh and rh
    shoulder_mid = ((ls[0] + rs[0]) / 2, (ls[1] + rs[1]) / 2)
    hip_mid = ((lh[0] + rh[0]) / 2, (lh[1] + rh[1]) / 2)
    shoulder_width = hypot(rs[0] - ls[0], rs[1] - ls[1])
    if shoulder_width < 0.015:
        return MotionTarget(frame_index, shoulder_mid[0], shoulder_mid[1], 1.0, 0.0, 0.0, False)
    confidence = sum(p[2] for p in (ls, rs, lh, rh)) / 4.0
    rotation = degrees(atan2(rs[1] - ls[1], rs[0] - ls[0]))
    # Anchor at torso centre; a downstream rig renderer maps this anchor to its pelvis/torso.
    center_x = (shoulder_mid[0] + hip_mid[0]) / 2
    center_y = (shoulder_mid[1] + hip_mid[1]) / 2
    scale = max(0.45, min(2.5, shoulder_width / 0.22))
    return MotionTarget(frame_index, center_x, center_y, scale, rotation, confidence, confidence >= 0.35)


def smooth_motion_targets(
    targets: Iterable[MotionTarget], *, window: int = 3
) -> list[MotionTarget]:
    """Smooth jitter while preserving frame indices and missing-track gaps."""
    if window < 1 or window % 2 == 0:
        raise ValueError("window must be a positive odd integer.")
    ordered = sorted(targets, key=lambda item: item.frame_index)
    radius = window // 2
    result = []
    for index, current in enumerate(ordered):
        if not current.visible:
            result.append(current)
            continue
        neighbors = [
            item for item in ordered[max(0, index - radius): index + radius + 1]
            if item.visible and abs(item.frame_index - current.frame_index) <= radius
        ]
        if not neighbors:
            result.append(current)
            continue
        mean = lambda attr: sum(getattr(item, attr) for item in neighbors) / len(neighbors)
        result.append(MotionTarget(
            current.frame_index,
            mean("center_x"),
            mean("center_y"),
            mean("scale"),
            mean("rotation_degrees"),
            mean("confidence"),
            True,
        ))
    return result
