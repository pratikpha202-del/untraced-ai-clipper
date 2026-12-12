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
    is_naziya = character_id.lower() == "naziya"
    is_ayan = character_id.lower() == "ayan"
    era_text = str(description or "").lower()
    is_ancient_india = any(marker in era_text for marker in (
        "ancient india", "ancient indian", "takshashila", "taxila", "gurukul",
        "gurukula", "ashram", "vedic", "500 bce", "प्राचीन भारत", "तक्षशिला",
        "गुरुकुल", "आश्रम", "वैदिक", "आचार्य", "शिष्य",
    ))
    coat = (*palette["outfit"], 255)
    ancient_cloth = (207, 190, 151, 255)
    ancient_sash = (157, 91, 54, 255)
    coat_trim = (*palette["outfit_trim"], 255)
    scarf = (*palette.get("scarf", (190, 104, 125)), 255)
    skin = (*palette["skin"], 255)
    skin_shadow = (*palette["skin_shadow"], 255)
    hair = (*palette["hair"], 255)
    hair_shadow = tuple(round(channel * 0.62) for channel in palette["hair"])
    folder = Path("image_less") / ("rig_" + hashlib.sha256((character_id + emotion).encode()).hexdigest()[:10])
    out = root / folder

    def asset(name: str, size: tuple[int, int], fn) -> str:
        _save_part(out / f"{name}.png", size, fn)
        return (folder / f"{name}.png").as_posix()

    # Character-specific garment silhouettes: Ayan's open overshirt and
    # Naziya's longer A-line kurti with a rose dupatta over the shoulder.
    def draw_torso(d):
        if is_ancient_india:
            # Period-neutral cotton dhoti/uttariya silhouette; no modern shirt or jacket.
            d.polygon([(38, 8), (68, 0), (95, 18), (122, 0), (152, 8),
                       (184, 55), (174, 145), (164, 266), (26, 266),
                       (16, 145), (6, 55)], fill=ancient_cloth, outline=(91, 72, 51, 255))
            d.polygon([(68, 5), (95, 35), (122, 5), (111, 72), (95, 88),
                       (79, 72)], fill=skin)
            d.polygon([(120, 10), (151, 16), (133, 78), (112, 124),
                       (150, 260), (121, 266), (91, 128), (104, 70)],
                      fill=ancient_sash, outline=(105, 68, 45, 255))
            d.line((125, 32, 110, 106, 137, 240), fill=(225, 190, 142, 210), width=4)
            d.line((42, 135, 55, 252), fill=(171, 149, 113, 190), width=3)
        elif is_naziya:
            d.polygon([(38, 8), (68, 0), (95, 18), (122, 0), (152, 8),
                       (184, 55), (174, 145), (164, 266), (26, 266),
                       (16, 145), (6, 55)], fill=coat, outline=(28, 48, 52, 255))
            d.polygon([(68, 5), (95, 35), (122, 5), (111, 72), (95, 88),
                       (79, 72)], fill=coat_trim)
            d.line((95, 88, 95, 258), fill=(*palette["outfit_shadow"], 220), width=4)
            d.line((48, 112, 55, 250), fill=(*palette["outfit_trim"], 180), width=3)
            d.line((142, 112, 135, 250), fill=(*palette["outfit_trim"], 180), width=3)
            # Rose dupatta crosses the chest diagonally and falls along one side.
            d.polygon([(120, 12), (151, 16), (133, 78), (112, 124),
                       (150, 260), (121, 266), (91, 128), (104, 70)],
                      fill=scarf, outline=(105, 54, 70, 255))
            d.line((125, 32, 110, 106, 137, 240), fill=(235, 166, 174, 210), width=4)
        else:
            d.polygon([(38, 8), (68, 0), (95, 18), (122, 0), (152, 8),
                       (184, 55), (166, 128), (151, 258), (39, 258),
                       (24, 128), (6, 55)], fill=coat, outline=(22, 31, 45, 255))
            # Ivory T-shirt is visible between the open overshirt panels.
            d.polygon([(68, 5), (95, 35), (122, 5), (111, 72), (95, 88),
                       (79, 72)], fill=(229, 224, 207, 255))
            d.polygon([(28, 46), (68, 10), (88, 82), (78, 248), (42, 248)],
                      fill=(*palette["outfit_shadow"], 255))
            d.polygon([(162, 46), (122, 10), (102, 82), (112, 248), (148, 248)],
                      fill=coat)
            d.line((95, 88, 95, 250), fill=(*palette["outfit_shadow"], 210), width=3)
            d.line((34, 132, 54, 250), fill=(*palette["outfit_shadow"], 150), width=3)
            d.line((156, 132, 136, 250), fill=(*palette["outfit_shadow"], 150), width=3)
    torso = asset("torso", (190, 270), draw_torso)
    neck = asset("neck", (76, 76), lambda d: (
        d.rounded_rectangle((19, 2, 57, 73), radius=15, fill=skin),
        d.polygon([(19, 42), (57, 42), (63, 70), (13, 70)], fill=skin_shadow)))
    # A jaw-led face silhouette, rather than a featureless oval.
    head = asset("head", (160, 190), lambda d: (
        d.polygon([(17, 58), (28, 32), (52, 15), (80, 10),
                   (108, 15), (132, 32), (143, 58), (140, 112),
                   (132, 145), (108, 174), (80, 185), (52, 174),
                   (28, 145), (20, 112)], fill=skin),
        # Temple edges remain inside the cheek/jaw silhouette: no detached ear-like lobes.
        d.arc((24, 40, 136, 176), 18, 162, fill=(*skin_shadow[:3], 100), width=2)))
    def draw_hair(d):
        d.pieslice((7, -8, 153, 132), 180, 360, fill=hair)
        if is_naziya:
            # Soft bangs and long side locks distinguish Naziya's silhouette.
            d.polygon([(12, 76), (15, 28), (43, 4), (72, 12), (92, 0),
                       (126, 8), (151, 48), (145, 91), (128, 113),
                       (119, 68), (101, 87), (82, 56), (66, 88),
                       (48, 62), (32, 100), (20, 91)], fill=hair)
            d.polygon([(20, 65), (38, 44), (58, 48), (72, 82),
                       (88, 49), (107, 44), (130, 64), (113, 91),
                       (92, 75), (73, 100), (54, 78), (35, 94)], fill=hair)
            d.line((38, 20, 54, 57, 67, 72), fill=(*hair_shadow, 180), width=3)
        else:
            # Neat side-swept fringe rather than the shared spiky hairstyle.
            d.polygon([(12, 76), (15, 28), (43, 4), (72, 12), (92, 0),
                       (126, 8), (151, 48), (145, 91), (126, 72),
                       (110, 48), (88, 63), (65, 55), (43, 74), (20, 91)],
                      fill=hair)
            d.polygon([(18, 57), (45, 23), (91, 15), (130, 36),
                       (99, 45), (66, 56), (38, 82)], fill=hair)
            d.line((38, 20, 72, 39, 111, 42), fill=(*hair_shadow, 180), width=3)
    hair_layer = asset("hair", (160, 120), draw_hair)
    upper_arm = lambda color: lambda d: (
        d.polygon([(24, 4), (54, 4), (67, 28), (58, 104),
                   (49, 137), (26, 130), (13, 99), (13, 32)], fill=color),
        d.ellipse((18, 0, 62, 34), fill=color))
    forearm = lambda d: (
        d.polygon([(22, 4), (56, 4), (62, 28), (53, 105),
                   (43, 119), (26, 114), (16, 92), (17, 28)], fill=skin),
        d.line((24, 28, 22, 82), fill=skin_shadow, width=3))
    thigh = lambda color: lambda d: (
        d.polygon([(13, 5), (58, 5), (68, 32), (58, 145),
                   (48, 174), (22, 174), (12, 143), (4, 32)], fill=color),
        d.ellipse((10, 0, 62, 42), fill=color))
    shin = lambda color: lambda d: (
        d.polygon([(17, 4), (53, 4), (61, 32), (53, 132),
                   (45, 153), (25, 153), (16, 132), (9, 32)], fill=color))
    if is_ancient_india:
        foot = lambda d: (
            d.polygon([(8, 22), (30, 12), (66, 12), (91, 24), (88, 39),
                       (58, 43), (20, 39)], fill=skin),
            d.ellipse((70, 18, 91, 34), fill=skin_shadow))
    else:
        foot = lambda d: (
            d.rounded_rectangle((5, 13, 92, 44), radius=15, fill=(218, 225, 230, 255)),
            d.ellipse((8, 8, 38, 45), fill=(218, 225, 230, 255)))
    eye = asset("eyes_open", (110, 42), lambda d: (
        d.ellipse((7, 7, 47, 36), fill=(250, 247, 237, 255)),
        d.ellipse((63, 7, 103, 36), fill=(250, 247, 237, 255)),
        d.ellipse((19, 8, 38, 35), fill=(62, 93, 115, 255)),
        d.ellipse((75, 8, 94, 35), fill=(62, 93, 115, 255)),
        d.ellipse((24, 10, 34, 34), fill=(18, 24, 34, 255)),
        d.ellipse((80, 10, 90, 34), fill=(18, 24, 34, 255)),
        d.ellipse((25, 12, 29, 17), fill=(255, 255, 255, 255)),
        d.ellipse((81, 12, 85, 17), fill=(255, 255, 255, 255))))
    brows = asset("eyebrows", (110, 24), lambda d: (
        d.arc((7, 4, 47, 20), 195, 345, fill=(*hair[:3], 255), width=4),
        d.arc((63, 4, 103, 20), 195, 345, fill=(*hair[:3], 255), width=4)))
    nose = asset("nose", (30, 38), lambda d: (
        d.line((14, 3, 12, 26), fill=(*skin_shadow[:3], 175), width=2),
        d.arc((6, 19, 25, 33), 15, 160, fill=(*skin_shadow[:3], 210), width=2)))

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
    mouth_closed = asset("mouth_closed", (34, 24), lambda d: d.arc((3, 0, 31, 22), 5, 175, fill=(100, 42, 48, 255), width=3))
    mouth_half = asset("mouth_half", (34, 24), lambda d: (
        d.ellipse((7, 5, 27, 19), fill=(100, 42, 48, 255)),
        d.arc((8, 5, 26, 17), 0, 180, fill=(216, 132, 128, 255), width=2)))
    mouth_open = asset("mouth_open", (34, 24), lambda d: (
        d.ellipse((5, 2, 29, 22), fill=(92, 34, 43, 255)),
        d.ellipse((10, 4, 24, 9), fill=(224, 173, 159, 255))))
    mouth = mouth_closed

    rig: list[dict[str, Any]] = [
        {"id": "torso", "asset": torso, "x": 0, "y": -260, "pivot": [95, 250],
         "idle_motion": {"frequency_hz": 0.28, "scale_amplitude": 0.008}},
        {"id": "neck", "parent": "torso", "asset": neck, "x": 0, "y": -226, "pivot": [38, 8]},
        {"id": "head", "parent": "torso", "asset": head, "x": 0, "y": -205, "pivot": [80, 165],
         "constraints": {"rigid_head": True, "max_translation_px": 2.5, "max_rotation_degrees": 10 if (is_ayan or is_naziya) else 2}},
        {"id": "hair", "parent": "head", "asset": hair_layer, "x": 0, "y": -116,
         "pivot": [80, 60], "idle_motion": {"frequency_hz": 0.5, "rotation_amplitude": 0.0}},
        {"id": "brows", "parent": "head", "asset": brows, "x": 0, "y": -105, "pivot": [55, 12]},
        {"id": "eyes", "parent": "head", "asset": eye, "x": 0, "y": -83, "pivot": [55, 21]},
        {"id": "eyelids", "parent": "head", "asset": eyelids_open, "x": 0, "y": -83,
         "pivot": [55, 21], "states": {
             "open": eyelids_open, "half": eyelids_half, "closed": eyelids_closed}},
        {"id": "nose", "parent": "head", "asset": nose, "x": 0, "y": -61, "pivot": [15, 19]},
        {"id": "mouth", "parent": "head", "asset": mouth, "x": 0, "y": -43, "pivot": [17, 12],
         "states": {"closed": mouth_closed, "half": mouth_half, "open": mouth_open},
         "transition_seconds": 0.06},
    ]
    for side, sign in (("left", -1), ("right", 1)):
        rig.extend([
            {"id": f"{side}_upper_arm", "parent": "torso",
             "asset": asset(f"{side}_upper_arm", (80, 145), upper_arm(skin if is_ancient_india else coat)),
             "x": sign * 75, "y": -185, "pivot": [40, 15]},
            {"id": f"{side}_forearm", "parent": f"{side}_upper_arm",
             "asset": asset(f"{side}_forearm", (80, 125), forearm),
             "x": 0, "y": 112, "pivot": [40, 12]},
            {"id": f"{side}_thigh", "parent": "torso",
             "asset": asset(f"{side}_thigh", (72, 180), thigh(ancient_cloth if is_ancient_india else coat)),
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
    if not 0 < duration <= 120 or not 2 <= fps <= 60:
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
