"""Map solved two-bone IK geometry onto hierarchical 2D rig rotations.

Bind angles describe each unrotated artwork segment's direction in its own
local coordinate system, measured in screen-space degrees from +X.
"""
from __future__ import annotations

import math
from typing import Any

from .two_bone_ik import IKError, IKResult, Point, solve_two_bone_ik


class RigIKError(ValueError):
    """Invalid rig IK chain metadata or transform mapping."""


def validate_ik_chains(rig: list[dict[str, Any]], chains: Any) -> list[dict[str, Any]]:
    """Validate explicit chain references without changing legacy rig data."""
    if not isinstance(chains, list):
        raise RigIKError("ik_chains must be a list")
    parts = {str(part.get("id", "")): part for part in rig}
    part_ids = set(parts)
    seen: set[str] = set()
    validated = []
    for index, chain in enumerate(chains):
        label = f"ik_chains[{index}]"
        if not isinstance(chain, dict):
            raise RigIKError(f"{label} must be an object")
        chain_id = str(chain.get("id", "")).strip()
        if not chain_id or chain_id in seen:
            raise RigIKError(f"{label}.id must be unique and non-empty")
        seen.add(chain_id)
        for field in ("root_part", "upper_part", "lower_part"):
            part_id = str(chain.get(field, "")).strip()
            if not part_id or part_id not in part_ids:
                raise RigIKError(f"{label}.{field} must reference an existing rig part")
        root_id, upper_id, lower_id = (str(chain[field]).strip() for field in ("root_part", "upper_part", "lower_part"))
        if len({root_id, upper_id, lower_id}) != 3:
            raise RigIKError(f"{label} must use distinct root, upper and lower parts")
        if str(parts[upper_id].get("parent", "")) != root_id:
            raise RigIKError(f"{label}.upper_part must be a direct child of root_part")
        if str(parts[lower_id].get("parent", "")) != upper_id:
            raise RigIKError(f"{label}.lower_part must be a direct child of upper_part")
        for field in ("upper_length", "lower_length"):
            try:
                value = float(chain[field])
            except (KeyError, TypeError, ValueError) as exc:
                raise RigIKError(f"{label}.{field} must be numeric") from exc
            if not math.isfinite(value) or value <= 0:
                raise RigIKError(f"{label}.{field} must be finite and positive")
        bend = chain.get("bend_direction", 1)
        if type(bend) is not int or bend not in (-1, 1):
            raise RigIKError(f"{label}.bend_direction must be -1 or 1")
        target = chain.get("target")
        if not isinstance(target, dict) or target.get("space", "world") not in ("world", "root_local"):
            raise RigIKError(f"{label}.target must declare world or root_local space")
        for coordinate in ("x", "y"):
            try:
                coordinate_value = float(target[coordinate])
            except (KeyError, TypeError, ValueError) as exc:
                raise RigIKError(f"{label}.target.{coordinate} must be numeric") from exc
            if not math.isfinite(coordinate_value):
                raise RigIKError(f"{label}.target.{coordinate} must be finite")
        for field in ("upper_bind_angle", "lower_bind_angle"):
            try:
                value = float(chain.get(field, 0.0))
            except (TypeError, ValueError) as exc:
                raise RigIKError(f"{label}.{field} must be numeric") from exc
            if not math.isfinite(value):
                raise RigIKError(f"{label}.{field} must be finite")
        validated.append(dict(chain))
    return validated


def _wrap_degrees(angle: float) -> float:
    return (angle + 180.0) % 360.0 - 180.0


def map_ik_to_local_rotations(
    result: IKResult,
    parent_world_rotation: float,
    upper_bind_angle: float = 0.0,
    lower_bind_angle: float = 0.0,
) -> dict[str, float]:
    """Convert solved world-space segment directions into parent-relative rotations."""
    values = (parent_world_rotation, upper_bind_angle, lower_bind_angle)
    if not all(math.isfinite(float(value)) for value in values):
        raise RigIKError("rotation mapping inputs must be finite")
    upper_world = math.degrees(math.atan2(
        result.joint.y - result.root.y, result.joint.x - result.root.x
    ))
    lower_world = math.degrees(math.atan2(
        result.target.y - result.joint.y, result.target.x - result.joint.x
    ))
    upper_local = _wrap_degrees(upper_world - parent_world_rotation - upper_bind_angle)
    # The lower segment is parented to the upper segment, so subtract the
    # upper segment's world orientation to obtain its local child rotation.
    lower_local = _wrap_degrees(lower_world - upper_world - lower_bind_angle)
    return {
        "upper_rotation": upper_local,
        "lower_rotation": lower_local,
        "upper_world_rotation": upper_world,
        "lower_world_rotation": lower_world,
    }


def solve_rig_ik_chain(
    root: tuple[float, float],
    target: tuple[float, float],
    upper_length: float,
    lower_length: float,
    parent_world_rotation: float = 0.0,
    upper_bind_angle: float = 0.0,
    lower_bind_angle: float = 0.0,
    bend_direction: int = 1,
) -> tuple[IKResult, dict[str, float]]:
    """Solve a chain and return geometry plus parent-relative rotation overrides."""
    try:
        result = solve_two_bone_ik(root, target, upper_length, lower_length, bend_direction)
    except IKError as exc:
        raise RigIKError(str(exc)) from exc
    return result, map_ik_to_local_rotations(
        result, parent_world_rotation, upper_bind_angle, lower_bind_angle
    )
