"""Deterministic procedural biped gait sampling with planted stance feet."""
from __future__ import annotations
import math
from typing import Any

class GaitError(ValueError):
    """Invalid gait parameters or sample time."""

def _finite(value: Any, name: str) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise GaitError(f"{name} must be numeric") from exc
    if not math.isfinite(result):
        raise GaitError(f"{name} must be finite")
    return result

def _leg_sample(phase: float, *, root_x: float, ground_y: float, speed: float,
                period: float, stride_length: float, lift: float,
                stance_fraction: float) -> dict[str, float | bool]:
    if phase < stance_fraction:
        elapsed = phase * period
        return {"foot_x": root_x - speed * elapsed, "foot_y": ground_y,
                "foot_lift": 0.0, "phase": phase, "stance": True}
    swing = (phase - stance_fraction) / (1.0 - stance_fraction)
    height = lift * math.sin(math.pi * swing)
    return {"foot_x": root_x + stride_length * (swing - 0.5),
            "foot_y": ground_y - height, "foot_lift": height,
            "phase": phase, "stance": False}

def sample_gait(time_seconds: float, *, root_x: float, ground_y: float,
                speed: float, period: float = 1.0, stride_length: float = 48.0,
                foot_lift: float = 18.0, stance_fraction: float = 0.6,
                pelvis_bob: float = 4.0, arm_swing: float = 18.0) -> dict[str, Any]:
    """Return left/right foot targets and simple body/arm motion targets.

    root_x is the character root's world x at time_seconds. speed should match
    the root trajectory. A stance foot remains fixed in world space.
    """
    v = {k: _finite(x, k) for k, x in {
        "time_seconds": time_seconds, "root_x": root_x, "ground_y": ground_y,
        "speed": speed, "period": period, "stride_length": stride_length,
        "foot_lift": foot_lift, "stance_fraction": stance_fraction,
        "pelvis_bob": pelvis_bob, "arm_swing": arm_swing}.items()}
    if v["time_seconds"] < 0:
        raise GaitError("time_seconds must be non-negative")
    if v["period"] <= 0 or v["stride_length"] <= 0:
        raise GaitError("period and stride_length must be positive")
    if v["speed"] < 0 or v["foot_lift"] < 0:
        raise GaitError("speed and foot_lift must be non-negative")
    if not 0 < v["stance_fraction"] < 1:
        raise GaitError("stance_fraction must be between 0 and 1")
    phase_l = (v["time_seconds"] / v["period"]) % 1.0
    phase_r = (phase_l + 0.5) % 1.0
    common = {"root_x": v["root_x"], "ground_y": v["ground_y"],
              "speed": v["speed"], "period": v["period"],
              "stride_length": v["stride_length"], "lift": v["foot_lift"],
              "stance_fraction": v["stance_fraction"]}
    left = _leg_sample(phase_l, **common)
    right = _leg_sample(phase_r, **common)
    bob = v["pelvis_bob"] * (0.5 - 0.5 * math.cos(4 * math.pi * phase_l))
    arm = v["arm_swing"] * math.sin(2 * math.pi * phase_l)
    return {"time": v["time_seconds"], "root_x": v["root_x"],
            "pelvis_y_offset": bob, "torso_rotation": 2 * math.sin(2 * math.pi * phase_l),
            "left_leg": left, "right_leg": right,
            "left_arm_rotation": arm, "right_arm_rotation": -arm}
