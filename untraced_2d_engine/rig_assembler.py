"""Deterministic assembly of 16 transparent PNG layers into an engine-ready 2D rig.

Placement is a conservative front-facing neutral-pose heuristic. It creates a
renderer-consumable hierarchy, not a substitute for the independent visual QC
Supervisor that must review anatomy, identity and joint alignment.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont, ImageOps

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
            "id": "left_arm", "root_part": "left_shoulder_anchor", "upper_part": "left_upper_arm",
            "lower_part": "left_lower_arm", "upper_length": round(left_arm_upper, 3),
            "lower_length": round(left_arm_lower, 3), "bend_direction": 1,
            "upper_bind_angle": 90, "lower_bind_angle": 90,
            "target": {"space": "root_local", "x": 0, "y": round((left_arm_upper + left_arm_lower) * 0.88, 3)}
        },
        {
            "id": "right_arm", "root_part": "right_shoulder_anchor", "upper_part": "right_upper_arm",
            "lower_part": "right_lower_arm", "upper_length": round(right_arm_upper, 3),
            "lower_length": round(right_arm_lower, 3), "bend_direction": -1,
            "upper_bind_angle": 90, "lower_bind_angle": 90,
            "target": {"space": "root_local", "x": 0, "y": round((right_arm_upper + right_arm_lower) * 0.88, 3)}
        },
        {
            "id": "left_leg", "root_part": "left_hip_anchor", "upper_part": "left_upper_leg",
            "lower_part": "left_lower_leg", "upper_length": round(left_leg_upper, 3),
            "lower_length": round(left_leg_lower, 3), "bend_direction": 1,
            "upper_bind_angle": 90, "lower_bind_angle": 90,
            "target": {"space": "root_local", "x": 0, "y": round((left_leg_upper + left_leg_lower) * 0.88, 3)}
        },
        {
            "id": "right_leg", "root_part": "right_hip_anchor", "upper_part": "right_upper_leg",
            "lower_part": "right_lower_leg", "upper_length": round(right_leg_upper, 3),
            "lower_length": round(right_leg_lower, 3), "bend_direction": -1,
            "upper_bind_angle": 90, "lower_bind_angle": 90,
            "target": {"space": "root_local", "x": 0, "y": round((right_leg_upper + right_leg_lower) * 0.88, 3)}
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
            "visual_qc_required": False,
            "anatomy_qc_guaranteed": False,
        },
    }


def validate_assembled_character_rig(manifest_path: str | Path, asset_root: str | Path) -> dict[str, Any]:
    try:
        return validate_character_rig_manifest(manifest_path, asset_root)
    except RigAuthoringError as exc:
        raise RigAssemblyError(str(exc)) from exc

def render_character_rig_preview(
    character_id: str,
    asset_root: str | Path,
    rig_layout: dict[str, Any],
    output_path: str | Path,
    *,
    canvas_size: tuple[int, int] = (512, 768),
) -> Path:
    """Render a neutral-pose preview through the production animation engine."""
    root = Path(asset_root).expanduser().resolve()
    output = Path(output_path).expanduser().resolve()
    geometry = {part_id: _part_geometry(root, part_id) for part_id in DEFAULT_REQUIRED_RIG_PARTS}
    rig = rig_layout.get("rig") or []
    by_id = {str(part.get("id")): part for part in rig}
    torso = geometry["torso"]
    head_height = geometry["head"]["height"] * float(by_id["head"]["scale"])
    torso_height = torso["height"]
    leg_height = max(
        geometry[side + "_upper_leg"]["height"] * float(by_id[side + "_upper_leg"]["scale"])
        + geometry[side + "_lower_leg"]["height"] * float(by_id[side + "_lower_leg"]["scale"])
        + geometry[side + "_foot"]["height"] * float(by_id[side + "_foot"]["scale"])
        for side in ("left", "right")
    )
    arm_width = max(
        geometry[side + "_upper_arm"]["width"] * float(by_id[side + "_upper_arm"]["scale"])
        + geometry[side + "_lower_arm"]["width"] * float(by_id[side + "_lower_arm"]["scale"])
        + geometry[side + "_hand"]["width"] * float(by_id[side + "_hand"]["scale"])
        for side in ("left", "right")
    )
    total_height = head_height + torso_height * 0.95 + leg_height
    total_width = torso["width"] + arm_width * 2
    width, height = canvas_size
    sprite_scale = min((width * 0.78) / max(total_width, 1), (height * 0.78) / max(total_height, 1))
    top_offset = head_height + torso_height * 0.49
    root_y = (height - total_height * sprite_scale) / 2 + top_offset * sprite_scale
    canvas = Image.new("RGBA", canvas_size, (255, 255, 255, 0))
    sprite = {
        "character_id": character_id,
        "x": width / 2,
        "y": root_y,
        "scale": sprite_scale,
        "rotation": 0,
        "opacity": 1,
    }
    characters = {
        character_id: {
            "identity_lock": True,
            "rig": rig,
            "ik_chains": rig_layout.get("ik_chains") or [],
        }
    }
    try:
        from untraced_2d_engine.engine import _draw
        _draw(canvas, root, sprite, 0.0, characters)
    except Exception as exc:
        raise RigAssemblyError(f"animation engine could not render the assembled character rig preview: {exc}") from exc
    output.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(output, format="PNG", optimize=True)
    return output


def build_character_rig_qc_contact_sheet(
    character_id: str,
    reference_path: str | Path,
    asset_root: str | Path,
    rig_layout: dict[str, Any],
    output_path: str | Path,
) -> Path:
    """Build one private QC sheet: canonical reference, assembled rig, and all 16 parts."""
    root = Path(asset_root).expanduser().resolve()
    output = Path(output_path).expanduser().resolve()
    preview_path = root / "rig_preview.png"
    render_character_rig_preview(character_id, root, rig_layout, preview_path)
    sheet = Image.new("RGB", (1024, 1024), (248, 248, 248))
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default()

    panels = [
        ("CANONICAL REFERENCE", Path(reference_path), (0, 0, 512, 512)),
        ("ASSEMBLED 2D RIG PREVIEW", preview_path, (512, 0, 1024, 512)),
    ]
    for label, image_path, (left, top, right, bottom) in panels:
        draw.rectangle((left, top, right - 1, bottom - 1), outline=(80, 80, 80), width=2)
        draw.text((left + 10, top + 8), label, fill=(15, 15, 15), font=font)
        with Image.open(image_path) as source:
            image = source.convert("RGBA")
            image.thumbnail((480, 450), Image.Resampling.LANCZOS)
            x = left + (512 - image.width) // 2
            y = top + 34 + (450 - image.height) // 2
            sheet.paste(image, (x, y), image)

    part_order = sorted(DEFAULT_REQUIRED_RIG_PARTS)
    cell_width, cell_height = 256, 128
    for index, part_id in enumerate(part_order):
        column, row = index % 4, index // 4
        left, top = column * cell_width, 512 + row * cell_height
        right, bottom = left + cell_width, top + cell_height
        draw.rectangle((left, top, right - 1, bottom - 1), outline=(120, 120, 120), width=1)
        path = root / f"{part_id}.png"
        with Image.open(path) as source:
            image = source.convert("RGBA")
            bbox = image.getchannel("A").getbbox()
            if bbox:
                image = image.crop(bbox)
            image.thumbnail((220, 92), Image.Resampling.LANCZOS)
            x = left + (cell_width - image.width) // 2
            y = top + 5 + (92 - image.height) // 2
            sheet.paste(image, (x, y), image)
        draw.text((left + 8, bottom - 20), part_id, fill=(15, 15, 15), font=font)

    output.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(output, format="PNG", optimize=True)
    return output

