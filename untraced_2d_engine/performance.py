"""Performance-driven 2D character acting for layered UNTRACED rigs.

This module produces deterministic local joint offsets for authored transparent
sprite rigs. It does not turn a flattened image into an articulated character;
rig parts and pivots must be authored first.
"""
from __future__ import annotations

import math
import re
from typing import Any


class PerformanceError(ValueError):
    """Invalid performance request or rig metadata."""


_ACTIONS = {"idle", "walk", "run", "talk", "wave", "turn"}
_ALIASES = {
    "head": {"head", "neck_head"},
    "torso": {"torso", "body", "chest", "spine"},
    "left_upper_arm": {"left_upper_arm", "upper_arm_left", "arm_upper_l", "l_upper_arm", "left_arm"},
    "right_upper_arm": {"right_upper_arm", "upper_arm_right", "arm_upper_r", "r_upper_arm", "right_arm"},
    "left_forearm": {"left_forearm", "forearm_left", "lower_arm_l", "l_forearm"},
    "right_forearm": {"right_forearm", "forearm_right", "lower_arm_r", "r_forearm"},
    "left_hand": {"left_hand", "hand_left", "hand_l", "l_hand"},
    "right_hand": {"right_hand", "hand_right", "hand_r", "r_hand"},
    "left_thigh": {"left_thigh", "thigh_left", "upper_leg_l", "l_thigh", "left_leg"},
    "right_thigh": {"right_thigh", "thigh_right", "upper_leg_r", "r_thigh", "right_leg"},
    "left_shin": {"left_shin", "shin_left", "lower_leg_l", "l_shin"},
    "right_shin": {"right_shin", "shin_right", "lower_leg_r", "r_shin"},
}


def _part_roles(rig: list[dict[str, Any]]) -> dict[str, str]:
    found: dict[str, str] = {}
    for part in rig:
        if not isinstance(part, dict) or not str(part.get("id", "")).strip():
            raise PerformanceError("every rig part requires a non-empty id")
        raw = str(part.get("role", part["id"])).lower()
        normalized = re.sub(r"[^a-z0-9]+", "_", raw).strip("_")
        for role, aliases in _ALIASES.items():
            if normalized in aliases or normalized == role:
                if role in found:
                    raise PerformanceError(f"rig has more than one part for role: {role}")
                found[role] = str(part["id"])
    return found


def sample_performance_pose(
    performance: dict[str, Any], rig: list[dict[str, Any]], seconds: float
) -> dict[str, dict[str, float]]:
    """Sample a named acting performance into per-joint x/y/rotation offsets.

    Angles are degrees; translations are pixels in each part's parent space.
    The returned offsets are intentionally subtle and bounded for anime acting.
    """
    if not isinstance(performance, dict):
        raise PerformanceError("performance must be an object")
    action = str(performance.get("action", "idle")).lower()
    if action not in _ACTIONS:
        raise PerformanceError(f"unsupported performance action: {action}")
    try:
        t = float(seconds)
        speed = float(performance.get("speed", 1.0))
        intensity = float(performance.get("intensity", 1.0))
        phase_offset = float(performance.get("phase", 0.0))
    except (TypeError, ValueError) as exc:
        raise PerformanceError("performance timing and intensity values must be numeric") from exc
    if not math.isfinite(t) or t < 0 or not math.isfinite(speed) or not 0.1 <= speed <= 4:
        raise PerformanceError("seconds must be non-negative and speed must be in 0.1..4")
    if not math.isfinite(intensity) or not 0 <= intensity <= 1:
        raise PerformanceError("intensity must be in 0..1")
    if not math.isfinite(phase_offset):
        raise PerformanceError("phase must be finite")

    roles = _part_roles(rig)
    pose: dict[str, dict[str, float]] = {}

    def add(role: str, *, x: float = 0, y: float = 0, rotation: float = 0) -> None:
        part_id = roles.get(role)
        if part_id is None:
            return
        entry = pose.setdefault(part_id, {"x": 0.0, "y": 0.0, "rotation": 0.0})
        entry["x"] += x * intensity
        entry["y"] += y * intensity
        entry["rotation"] += rotation * intensity

    phase = 2 * math.pi * (1.7 if action in {"walk", "talk"} else 2.5) * t * speed + phase_offset
    if action == "idle":
        breath = math.sin(2 * math.pi * 0.24 * t * speed + phase_offset)
        add("torso", y=-1.8 * breath)
        add("head", rotation=1.0 * math.sin(phase * 0.5))
        add("left_upper_arm", rotation=1.2 * breath)
        add("right_upper_arm", rotation=-1.2 * breath)
    elif action in {"walk", "run"}:
        running = action == "run"
        stride = 42.0 if running else 25.0
        lift = 4.5 if running else 2.4
        arm_swing = 23.0 if running else 14.0
        leg_swing = 31.0 if running else 20.0
        bob = abs(math.sin(phase)) * lift
        add("torso", y=-bob, rotation=(3.0 if running else 1.6) * math.sin(phase))
        add("head", y=-bob * 0.25, rotation=-1.2 * math.sin(phase))
        add("left_upper_arm", rotation=arm_swing * math.sin(phase + math.pi))
        add("right_upper_arm", rotation=arm_swing * math.sin(phase))
        add("left_forearm", rotation=7.0 + 4.0 * math.sin(phase))
        add("right_forearm", rotation=7.0 - 4.0 * math.sin(phase))
        add("left_thigh", rotation=leg_swing * math.sin(phase))
        add("right_thigh", rotation=leg_swing * math.sin(phase + math.pi))
        add("left_shin", rotation=max(0.0, -stride * 0.45 * math.sin(phase)))
        add("right_shin", rotation=max(0.0, stride * 0.45 * math.sin(phase)))
    elif action == "talk":
        nod = math.sin(phase) * 2.2
        gesture = max(0.0, math.sin(phase * 0.5))
        add("torso", y=-0.8 * abs(math.sin(phase)))
        add("head", rotation=nod)
        add("right_upper_arm", rotation=-8.0 - 9.0 * gesture)
        add("right_forearm", rotation=-12.0 + 12.0 * gesture)
        add("right_hand", rotation=8.0 * gesture)
    elif action == "wave":
        pulse = math.sin(2 * math.pi * 1.25 * t * speed + phase_offset)
        add("right_upper_arm", rotation=-48.0)
        add("right_forearm", rotation=-35.0 + 22.0 * pulse)
        add("right_hand", rotation=12.0 * pulse)
        add("head", rotation=1.5 * math.sin(phase))
    elif action == "turn":
        duration = max(0.2, float(performance.get("duration", 1.0)))
        progress = min(1.0, t * speed / duration)
        eased = progress * progress * (3.0 - 2.0 * progress)
        direction = -1.0 if performance.get("direction", "right") == "left" else 1.0
        add("torso", rotation=direction * 24.0 * eased)
        add("head", rotation=direction * 32.0 * eased)
        add("left_upper_arm", rotation=-5.0 * eased)
        add("right_upper_arm", rotation=5.0 * eased)

    return pose
