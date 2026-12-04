"""Procedural anatomical character rig and lightweight physiology animation.

This is an animation model inspired by human anatomy/physiology, not a clinical simulator.
Angles are artistic 2D approximations; each joint remains bounded for stable rendering.
"""
from __future__ import annotations

import hashlib
import math
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from .biomechanics import solve_two_bone_ik
from .color_design import resolve_character_palette


def _save_part(path: Path, size: tuple[int, int], draw_fn) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGBA", size, (0, 0, 0, 0))
    draw_fn(ImageDraw.Draw(image))
    image.save(path)


def build_anatomical_rig(root: Path, character_id: str, description: str,
                         emotion: str = "neutral", palette: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Generate reusable separated body-part artwork with anatomical joint pivots."""
    palette = palette or resolve_character_palette(description)
    coat = (*palette["outfit"], 255)
    coat_trim = (*palette["outfit_trim"], 255)
    skin = (*palette["skin"], 255)
    skin_shadow = (*palette["skin_shadow"], 255)
    hair = (*palette["hair"], 255)
    folder = Path("image_less") / ("rig_" + hashlib.sha256((character_id + emotion).encode()).hexdigest()[:10])
    out = root / folder

    def asset(name: str, size: tuple[int, int], fn) -> str:
        _save_part(out / f"{name}.png", size, fn)
        return (folder / f"{name}.png").as_posix()

    torso = asset("torso", (190, 270), lambda d: (
        d.rounded_rectangle((12, 5, 178, 260), radius=42, fill=coat),
        d.polygon([(72, 12), (95, 65), (118, 12), (109, 190), (82, 190)], fill=coat_trim),
        d.line((95, 65, 95, 250), fill=(*palette["outfit_shadow"], 255), width=5)))
    head = asset("head", (160, 190), lambda d: (
        d.ellipse((15, 8, 145, 175), fill=skin)))
    hair_layer = asset("hair", (160, 120), lambda d: (
        d.pieslice((9, -5, 151, 125), 180, 360, fill=hair),
        d.polygon([(18, 70), (20, 24), (60, 0), (95, 18), (130, 0), (153, 56),
                   (140, 98), (112, 65), (88, 90), (62, 61), (39, 94)], fill=hair)))
    upper_arm = lambda color: lambda d: d.rounded_rectangle((18, 8, 62, 128), radius=21, fill=color)
    forearm = lambda d: (d.rounded_rectangle((20, 5, 58, 112), radius=18, fill=skin), d.line((24, 18, 24, 96), fill=skin_shadow, width=3))
    thigh = lambda color: lambda d: d.rounded_rectangle((8, 8, 62, 168), radius=23, fill=color)
    shin = lambda color: lambda d: d.rounded_rectangle((12, 5, 58, 150), radius=19, fill=color)
    foot = lambda d: d.rounded_rectangle((5, 8, 92, 42), radius=16, fill=(218, 225, 230, 255))
    eye = asset("eyes_open", (110, 42), lambda d: (
        d.ellipse((12, 8, 42, 34), fill=(250, 247, 237, 255)),
        d.ellipse((68, 8, 98, 34), fill=(250, 247, 237, 255)),
        d.ellipse((23, 11, 35, 32), fill=(25, 32, 45, 255)),
        d.ellipse((79, 11, 91, 32), fill=(25, 32, 45, 255))))
    eyelids_open = asset("eyelids_open", (110, 42), lambda d: None)
    eyelids_half = asset("eyelids_half", (110, 42), lambda d: (
        d.polygon([(12, 8), (20, 8), (34, 8), (42, 15), (42, 22),
                   (12, 22)], fill=skin),
        d.polygon([(68, 15), (76, 8), (90, 8), (98, 8), (98, 22),
                   (68, 22)], fill=skin),
        d.arc((12, 8, 42, 34), 5, 175, fill=(45, 35, 35, 255), width=3),
        d.arc((68, 8, 98, 34), 5, 175, fill=(45, 35, 35, 255), width=3)))
    eyelids_closed = asset("eyelids_closed", (110, 42), lambda d: (
        d.ellipse((12, 8, 42, 34), fill=skin),
        d.ellipse((68, 8, 98, 34), fill=skin),
        d.line((10, 22, 44, 22), fill=(45, 35, 35, 255), width=4),
        d.line((66, 22, 100, 22), fill=(45, 35, 35, 255), width=4)))
    mouth = asset("mouth", (34, 24), lambda d: d.arc((3, 0, 31, 22), 5, 175, fill=(100, 42, 48, 255), width=3))

    rig: list[dict[str, Any]] = [
        {"id": "torso", "asset": torso, "x": 0, "y": -260, "pivot": [95, 250],
         "idle_motion": {"frequency_hz": 0.28, "scale_amplitude": 0.012}},
        {"id": "head", "parent": "torso", "asset": head, "x": 0, "y": -205, "pivot": [80, 165],
         "constraints": {"rigid_head": True, "max_translation_px": 4, "max_rotation_degrees": 6}},
        {"id": "hair", "parent": "head", "asset": hair_layer, "x": 0, "y": -116,
         "pivot": [80, 60], "idle_motion": {"frequency_hz": 0.5, "rotation_amplitude": 0.45}},
        {"id": "eyes", "parent": "head", "asset": eye, "x": 0, "y": -83, "pivot": [55, 21]},
        {"id": "eyelids", "parent": "head", "asset": eyelids_open, "x": 0, "y": -83,
         "pivot": [55, 21], "states": {
             "open": eyelids_open, "half": eyelids_half, "closed": eyelids_closed}},
        {"id": "mouth", "parent": "head", "asset": mouth, "x": 0, "y": -48, "pivot": [17, 12]},
    ]
    for side, sign in (("left", -1), ("right", 1)):
        rig.extend([
            {"id": f"{side}_upper_arm", "parent": "torso",
             "asset": asset(f"{side}_upper_arm", (80, 145), upper_arm(coat)),
             "x": sign * 75, "y": -185, "pivot": [40, 15]},
            {"id": f"{side}_forearm", "parent": f"{side}_upper_arm",
             "asset": asset(f"{side}_forearm", (80, 125), forearm),
             "x": 0, "y": 112, "pivot": [40, 12]},
            {"id": f"{side}_thigh", "parent": "torso",
             "asset": asset(f"{side}_thigh", (72, 180), thigh(coat)),
             "x": sign * 42, "y": 0, "pivot": [36, 12]},
            {"id": f"{side}_shin", "parent": f"{side}_thigh",
             "asset": asset(f"{side}_shin", (72, 160), shin(coat)),
             "x": 0, "y": 155, "pivot": [36, 10]},
            {"id": f"{side}_foot", "parent": f"{side}_shin",
             "asset": asset(f"{side}_foot", (100, 52), foot),
             "x": sign * 10, "y": 145, "pivot": [12, 24]},
        ])
    return rig


def physiology_part_motion(duration: float, action: str, emotion: str,
                           fps: int = 12) -> dict[str, Any]:
    """Build gait, antagonist arm swing, breathing and reflex-like blink channels."""
    if not 0 < duration <= 120 or not 2 <= fps <= 30:
        raise ValueError("invalid physiology animation duration or fps")
    walking = any(word in action.lower() for word in ("walk", "run", "sprint", "चल", "धाव"))
    running = any(word in action.lower() for word in ("run", "sprint", "धाव"))
    fearful = any(word in emotion.lower() for word in ("fear", "afraid", "scared", "घाबर", "भय"))
    gait_hz = 2.45 if running else 1.65
    count = max(2, math.ceil(duration * fps))
    motions: dict[str, Any] = {}
    ids = ["torso", "left_upper_arm", "right_upper_arm", "left_forearm", "right_forearm",
           "left_thigh", "right_thigh", "left_shin", "right_shin", "left_foot", "right_foot"]
    for part_id in ids:
        keys = []
        for i in range(count + 1):
            t = duration * i / count
            phase = 2 * math.pi * gait_hz * t
            if part_id == "torso":
                # Small respiratory excursion, with slight extra amplitude under fear.
                amplitude = 0.018 if fearful else 0.012
                scale = 1.0 + amplitude * math.sin(2 * math.pi * 0.28 * t)
                rotation = 0.0
            elif walking and "upper_arm" in part_id:
                side = -1 if part_id.startswith("left") else 1
                rotation = side * math.sin(phase) * (24 if running else 15)
                scale = 1.0
            elif walking and ("thigh" in part_id or "shin" in part_id):
                side = -1 if part_id.startswith("left") else 1
                limb_phase = phase + (0.0 if side < 0 else math.pi)
                foot_target = (math.sin(limb_phase) * (48 if running else 30), 145.0)
                _, _, hip_angle, knee_angle = solve_two_bone_ik(
                    (0.0, 0.0), foot_target, 92.0, 88.0, bend=1
                )
                thigh_rotation = math.degrees(hip_angle) - 90.0
                knee_flexion = math.degrees(knee_angle - hip_angle)
                rotation = thigh_rotation if "thigh" in part_id else max(0.0, min(42.0, knee_flexion - 90.0))
                scale = 1.0
            elif walking and "forearm" in part_id:
                side = -1 if part_id.startswith("left") else 1
                rotation = side * (8 + 7 * math.sin(phase + 0.5))
                scale = 1.0
            elif walking and "shin" in part_id:
                side = -1 if part_id.startswith("left") else 1
                rotation = max(0.0, math.sin(phase + (0 if side < 0 else math.pi))) * 32
                scale = 1.0
            elif walking and "foot" in part_id:
                side = -1 if part_id.startswith("left") else 1
                rotation = -side * math.sin(phase + 0.4) * 10
                scale = 1.0
            else:
                rotation, scale = 0.0, 1.0
            keys.append({"time": round(t, 5), "rotation": round(rotation, 4),
                         "scale": round(scale, 5)})
        motions[part_id] = {"keyframes": keys, "easing": "linear"}
    # Natural frame-aware blink every few seconds; fear shortens the interval.
    blink_interval = 2.4 if fearful else 4.2
    frame_cushion = 2.0 / fps
    blink_states = [{"time": 0.0, "state": "open"}]
    blink = blink_interval
    while blink + frame_cushion * 3 < duration:
        blink_states.extend([
            {"time": round(blink, 5), "state": "half"},
            {"time": round(blink + frame_cushion, 5), "state": "closed"},
            {"time": round(blink + frame_cushion * 2, 5), "state": "half"},
            {"time": round(blink + frame_cushion * 3, 5), "state": "open"},
        ])
        blink += blink_interval
    motions["eyelids"] = {"states": blink_states}
    return motions
