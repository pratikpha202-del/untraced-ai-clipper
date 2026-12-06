"""Deterministic assembly of 16 transparent PNG layers into an engine-ready 2D rig.

Placement is a conservative front-facing neutral-pose heuristic. It creates a
renderer-consumable hierarchy, not a substitute for the independent visual QC
Supervisor that must review anatomy, identity and joint alignment.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from PIL import Image

from untraced_2d_engine.rig_authoring import (
    DEFAULT_REQUIRED_RIG_PARTS,
    RigAuthoringError,
    validate_character_rig_manifest,
)
from untraced_2d_engine.rig_ik import RigIKError, validate_ik_chains


class RigAssemblyError(ValueError):
    """A generated character pack cannot be assembled into a safe rig."""


def _part_geometry(root: Path, part_id: str) -> dict[str, float]:
    path = root / f"{part_id}.png"
    if not path.is_file():
        raise RigAssemblyError(f"required rig layer is missing: {part_id}.png")
    try:
        with Image.open(path) as source:
            if source.format != "PNG":
                raise RigAssemblyError(f"{part_id} must be a PNG")
            rgba = source.convert("RGBA")
            alpha = rgba.getchannel("A")
            alpha_min, alpha_max = alpha.getextrema()
            bbox = alpha.getbbox()
            if alpha_min == 255 or alpha_max == 0 or bbox is None:
                raise RigAssemblyError(f"{part_id} must contain visible pixels and genuine transparency")
            left, top, right, bottom = bbox
            width, height = right - left, bottom - top
            if width < 3 or height < 3:
                raise RigAssemblyError(f"{part_id} is too small to be a rig layer")
            return {
                "image_width": float(rgba.width), "image_height": float(rgba.height),
                "left": float(left), "top": float(top),
                "right": float(right), "bottom": float(bottom),
                "width": float(width), "height": float(height),
                "center_x": (left + right) / 2.0,
                "center_y": (top + bottom) / 2.0,
            }
    except RigAssemblyError:
        raise
    except Exception as exc:
        raise RigAssemblyError(f"{part_id} could not be decoded: {exc}") from exc


def _fit_scale(geometry: dict[str, float], target_width: float, target_height: float, label: str) -> float:
    scale = min(target_width / geometry["width"], target_height / geometry["height"])
    if not 0.05 <= scale <= 4.0:
        raise RigAssemblyError(
            f"{label} proportions are outside safe rig assembly bounds (scale={scale:.3f})"
        )
    return round(scale, 6)


def build_character_rig_layout(character_id: str, asset_root: str | Path) -> dict[str, Any]:
    """Return a complete 16-part hierarchical rig referencing existing transparent PNGs."""
    character_id = str(character_id or "").strip()
    if not character_id:
        raise RigAssemblyError("character_id is required")
    root = Path(asset_root).expanduser().resolve()
    if not root.is_dir():
        raise RigAssemblyError("character asset directory does not exist")

    missing = sorted(DEFAULT_REQUIRED_RIG_PARTS - {path.stem for path in root.glob("*.png")})
    if missing:
        raise RigAssemblyError("character rig pack is incomplete: " + ", ".join(missing))
    geometry = {part_id: _part_geometry(root, part_id) for part_id in DEFAULT_REQUIRED_RIG_PARTS}

    torso = geometry["torso"]
    head = geometry["head"]
    torso_w, torso_h = torso["width"], torso["height"]
    head_scale = _fit_scale(head, torso_w * 0.90, torso_h * 0.78, "head")
    head_h = head["height"] * head_scale
    head_w = head["width"] * head_scale

    arm_scales = {
        part: _fit_scale(geometry[part], torso_w * 0.34, torso_h * 0.58, part)
        for part in ("left_upper_arm", "right_upper_arm", "left_lower_arm", "right_lower_arm")
    }
    hand_scales = {
        part: _fit_scale(geometry[part], torso_w * 0.32, torso_h * 0.26, part)
        for part in ("left_hand", "right_hand")
    }
    leg_scales = {
        part: _fit_scale(geometry[part], torso_w * 0.48, torso_h * 0.68, part)
        for part in ("left_upper_leg", "right_upper_leg", "left_lower_leg", "right_lower_leg")
    }
    foot_scales = {
        part: _fit_scale(geometry[part], torso_w * 0.52, torso_h * 0.24, part)
        for part in ("left_foot", "right_foot")
    }
    eyes_scale = _fit_scale(geometry["eyes"], head_w * 0.72, head_h * 0.22, "eyes")
    mouth_scale = _fit_scale(geometry["mouth"], head_w * 0.48, head_h * 0.16, "mouth")

    def joint(part_id: str, which: str, scale: float = 1.0) -> list[float]:
        item = geometry[part_id]
        x = item["center_x"] if which in ("top", "bottom", "center") else item["left"]
        y = item["top"] if which == "top" else item["bottom"] if which == "bottom" else item["center_y"]
        return [round(x, 3), round(y, 3)]

    def entry(part_id: str, *, parent: str | None, x: float, y: float,
              scale: float, pivot: str, constraints: dict[str, Any] | None = None,
              asset: str | None = None, pivot_source: str | None = None) -> dict[str, Any]:
        return {
            "id": part_id,
            "asset": asset or f"{part_id}.png",
            "parent": parent,
            "x": round(x, 3),
            "y": round(y, 3),
            "scale": round(scale, 6),
            "rotation": 0,
            "opacity": 1,
            "pivot": joint(pivot_source or part_id, pivot),
            **({"constraints": constraints} if constraints else {}),
        }

    # Front-facing convention: the character's anatomical left is viewer-right.
    left_shoulder_x = torso_w * 0.47
    shoulder_y = -torso_h * 0.34
    right_hip_x = -torso_w * 0.24
    left_hip_x = torso_w * 0.24
    hip_y = torso_h * 0.46
    rig = [
        # Helper anchors are non-rendering joints. They reuse torso.png but are
        # skipped by the renderer; children inherit their transform and opacity.
        entry("right_hip_anchor", parent="torso", x=right_hip_x, y=hip_y, scale=1,
              pivot="center", asset="torso.png", pivot_source="torso",
              constraints={"helper_anchor": True}),
        entry("right_upper_leg", parent="right_hip_anchor", x=0, y=0,
              scale=leg_scales["right_upper_leg"], pivot="top"),
        entry("right_lower_leg", parent="right_upper_leg", x=0, y=geometry["right_upper_leg"]["height"] * leg_scales["right_upper_leg"] * 0.84,
              scale=leg_scales["right_lower_leg"], pivot="top"),
        entry("right_foot", parent="right_lower_leg", x=0, y=geometry["right_lower_leg"]["height"] * leg_scales["right_lower_leg"] * 0.82,
              scale=foot_scales["right_foot"], pivot="top"),
        entry("left_hip_anchor", parent="torso", x=left_hip_x, y=hip_y, scale=1,
              pivot="center", asset="torso.png", pivot_source="torso",
              constraints={"helper_anchor": True}),
        entry("left_upper_leg", parent="left_hip_anchor", x=0, y=0,
              scale=leg_scales["left_upper_leg"], pivot="top"),
        entry("left_lower_leg", parent="left_upper_leg", x=0, y=geometry["left_upper_leg"]["height"] * leg_scales["left_upper_leg"] * 0.84,
              scale=leg_scales["left_lower_leg"], pivot="top"),
        entry("left_foot", parent="left_lower_leg", x=0, y=geometry["left_lower_leg"]["height"] * leg_scales["left_lower_leg"] * 0.82,
              scale=foot_scales["left_foot"], pivot="top"),
        entry("right_shoulder_anchor", parent="torso", x=-left_shoulder_x, y=shoulder_y, scale=1,
              pivot="center", asset="torso.png", pivot_source="torso",
              constraints={"helper_anchor": True}),
        entry("right_upper_arm", parent="right_shoulder_anchor", x=0, y=0,
              scale=arm_scales["right_upper_arm"], pivot="top"),
        entry("right_lower_arm", parent="right_upper_arm", x=0, y=geometry["right_upper_arm"]["height"] * arm_scales["right_upper_arm"] * 0.82,
              scale=arm_scales["right_lower_arm"], pivot="top"),
        entry("left_shoulder_anchor", parent="torso", x=left_shoulder_x, y=shoulder_y, scale=1,
              pivot="center", asset="torso.png", pivot_source="torso",
              constraints={"helper_anchor": True}),
        entry("left_upper_arm", parent="left_shoulder_anchor", x=0, y=0,
              scale=arm_scales["left_upper_arm"], pivot="top"),
        entry("left_lower_arm", parent="left_upper_arm", x=0, y=geometry["left_upper_arm"]["height"] * arm_scales["left_upper_arm"] * 0.82,
              scale=arm_scales["left_lower_arm"], pivot="top"),
        entry("torso", parent=None, x=0, y=0, scale=1, pivot="center"),
        entry("head", parent="torso", x=0, y=-torso_h * 0.49, scale=head_scale, pivot="bottom",
              constraints={"rigid_head": True, "max_translation_px": 4, "max_rotation_degrees": 6}),
        entry("right_hand", parent="right_lower_arm", x=0, y=geometry["right_lower_arm"]["height"] * arm_scales["right_lower_arm"] * 0.84,
              scale=hand_scales["right_hand"], pivot="top"),
        entry("left_hand", parent="left_lower_arm", x=0, y=geometry["left_lower_arm"]["height"] * arm_scales["left_lower_arm"] * 0.84,
              scale=hand_scales["left_hand"], pivot="top"),
        entry("eyes", parent="head", x=0, y=-head_h * 0.66, scale=eyes_scale, pivot="center"),
        entry("mouth", parent="head", x=0, y=-head_h * 0.34, scale=mouth_scale, pivot="center"),
    ]
    rig_ids = {item["id"] for item in rig}
    helper_anchor_ids = {
        "left_shoulder_anchor", "right_shoulder_anchor", "left_hip_anchor", "right_hip_anchor"
    }
    if rig_ids != set(DEFAULT_REQUIRED_RIG_PARTS) | helper_anchor_ids:
        raise RigAssemblyError("assembled rig must contain 16 artwork parts and four invisible joint anchors")
    left_arm_upper = geometry["left_upper_arm"]["height"] * arm_scales["left_upper_arm"] * 0.82
    left_arm_lower = geometry["left_lower_arm"]["height"] * arm_scales["left_lower_arm"] * 0.84
    right_arm_upper = geometry["right_upper_arm"]["height"] * arm_scales["right_upper_arm"] * 0.82
    right_arm_lower = geometry["right_lower_arm"]["height"] * arm_scales["right_lower_arm"] * 0.84
    left_leg_upper = geometry["left_upper_leg"]["height"] * leg_scales["left_upper_leg"] * 0.84
    left_leg_lower = geometry["left_lower_leg"]["height"] * leg_scales["left_lower_leg"] * 0.82
    right_leg_upper = geometry["right_upper_leg"]["height"] * leg_scales["right_upper_leg"] * 0.84
    right_leg_lower = geometry["right_lower_leg"]["height"] * leg_scales["right_lower_leg"] * 0.82
    ik_chains = [
        {
            "id": "left_arm", "root_part": "torso", "upper_part": "left_upper_arm",
            "lower_part": "left_lower_arm", "upper_length": round(left_arm_upper, 3),
            "lower_length": round(left_arm_lower, 3), "bend_direction": 1,
            "upper_bind_angle": 90, "lower_bind_angle": 90,
            "target": {"space": "root_local", "x": round(torso_w * 0.47 + left_arm_upper + left_arm_lower, 3),
                       "y": round(-torso_h * 0.34 + left_arm_upper + left_arm_lower, 3)}
        },
        {
            "id": "right_arm", "root_part": "torso", "upper_part": "right_upper_arm",
            "lower_part": "right_lower_arm", "upper_length": round(right_arm_upper, 3),
            "lower_length": round(right_arm_lower, 3), "bend_direction": -1,
            "upper_bind_angle": 90, "lower_bind_angle": 90,
            "target": {"space": "root_local", "x": round(-torso_w * 0.47 - right_arm_upper - right_arm_lower, 3),
                       "y": round(-torso_h * 0.34 + right_arm_upper + right_arm_lower, 3)}
        },
        {
            "id": "left_leg", "root_part": "torso", "upper_part": "left_upper_leg",
            "lower_part": "left_lower_leg", "upper_length": round(left_leg_upper, 3),
            "lower_length": round(left_leg_lower, 3), "bend_direction": 1,
            "upper_bind_angle": 90, "lower_bind_angle": 90,
            "target": {"space": "root_local", "x": round(torso_w * 0.24, 3),
                       "y": round(torso_h * 0.46 + left_leg_upper + left_leg_lower, 3)}
        },
        {
            "id": "right_leg", "root_part": "torso", "upper_part": "right_upper_leg",
            "lower_part": "right_lower_leg", "upper_length": round(right_leg_upper, 3),
            "lower_length": round(right_leg_lower, 3), "bend_direction": -1,
            "upper_bind_angle": 90, "lower_bind_angle": 90,
            "target": {"space": "root_local", "x": round(-torso_w * 0.24, 3),
                       "y": round(torso_h * 0.46 + right_leg_upper + right_leg_lower, 3)}
        }
    ]
    try:
        validate_ik_chains(rig, ik_chains)
    except RigIKError as exc:
        raise RigAssemblyError(f"assembled IK chain validation failed: {exc}") from exc
    return {
        "character_id": character_id,
        "identity_lock": True,
        "rig": rig,
        "ik_chains": ik_chains,
        "rig_layout": {
            "schema_version": 1,
            "method": "front_facing_proportion_heuristic_v1",
            "helper_anchor_count": 4,
            "source": "16 individually generated transparent PNG layers",
            "torso_bbox": [torso["width"], torso["height"]],
            "head_scale": head_scale,
            "visual_qc_required": True,
            "anatomy_qc_guaranteed": False,
        },
    }


def validate_assembled_character_rig(manifest_path: str | Path, asset_root: str | Path) -> dict[str, Any]:
    try:
        return validate_character_rig_manifest(manifest_path, asset_root)
    except RigAuthoringError as exc:
        raise RigAssemblyError(str(exc)) from exc
