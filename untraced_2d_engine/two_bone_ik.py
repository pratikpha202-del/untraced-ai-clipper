"""Deterministic two-bone inverse kinematics for 2D character limbs.

Coordinates use screen space (x right, y down). The solver returns joint points;
it does not create art assets or infer anatomy from a flattened image.
"""
from __future__ import annotations
import math
from typing import NamedTuple

class Point(NamedTuple):
    x: float
    y: float

class IKResult(NamedTuple):
    root: Point
    joint: Point
    target: Point
    reachable: bool
    distance: float

class IKError(ValueError):
    """Invalid limb geometry or target."""

def solve_two_bone_ik(root: tuple[float, float], target: tuple[float, float],
                      upper_length: float, lower_length: float,
                      bend_direction: int = 1) -> IKResult:
    """Solve a 2D two-segment limb using the law of cosines.

    bend_direction=1 bends toward the positive perpendicular of root->target;
    -1 bends the opposite way. Unreachable targets are clamped to the nearest
    reachable point, and reachable reports whether the original target fit.
    """
    try:
        rx, ry = float(root[0]), float(root[1])
        tx, ty = float(target[0]), float(target[1])
        a, b = float(upper_length), float(lower_length)
    except (TypeError, ValueError, IndexError) as exc:
        raise IKError("root, target and segment lengths must be numeric") from exc
    if not all(math.isfinite(v) for v in (rx, ry, tx, ty, a, b)):
        raise IKError("IK inputs must be finite")
    if a <= 0 or b <= 0:
        raise IKError("segment lengths must be positive")
    if bend_direction not in (-1, 1):
        raise IKError("bend_direction must be -1 or 1")

    dx, dy = tx-rx, ty-ry
    raw_distance = math.hypot(dx, dy)
    minimum = abs(a-b) + 1e-9
    maximum = a+b
    distance = min(max(raw_distance, minimum), maximum)
    if raw_distance < 1e-12:
        ux, uy = 1.0, 0.0
    else:
        ux, uy = dx/raw_distance, dy/raw_distance
    ex, ey = rx + ux*distance, ry + uy*distance

    # Distance from root to the projection of the joint on root->end.
    along = (a*a - b*b + distance*distance) / (2*distance)
    height_sq = max(0.0, a*a - along*along)
    height = math.sqrt(height_sq)
    # Positive perpendicular in screen coordinates is (-uy, ux).
    jx = rx + ux*along - bend_direction*uy*height
    jy = ry + uy*along + bend_direction*ux*height
    return IKResult(Point(rx, ry), Point(jx, jy), Point(ex, ey),
                    minimum <= raw_distance <= maximum, raw_distance)
