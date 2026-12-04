"""Build the Ayan & Naziya mall-shopping scene with the owned 2D Studio engine.

All art is deterministic/local: original layered character rigs plus a custom mall plate.
No hosted image/video provider or paid generation quota is used.
"""
from __future__ import annotations

import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

from untraced_2d_engine.procedural_art import build_image_less_project

ROOT = Path(__file__).resolve().parent
ASSET_DIR = ROOT / "assets" / "ayan_naziya_mall"
W, H = 1080, 1920
FPS, DURATION = 24, 8.0


def build_mall_background() -> tuple[str, str]:
    ASSET_DIR.mkdir(parents=True, exist_ok=True)
    base = Image.new("RGBA", (W, H), (27, 34, 48, 255))
    px = base.load()
    for y in range(H):
        t = y / H
        c = (int(36 + 35*t), int(47 + 39*t), int(66 + 34*t), 255)
        for x in range(W):
            glow = max(0.0, 1 - abs(x - W*0.5)/(W*0.65))
            px[x, y] = (min(255, c[0]+int(23*glow)), min(255, c[1]+int(20*glow)), min(255, c[2]+int(12*glow)), 255)
    d = ImageDraw.Draw(base, "RGBA")
    # High glass atrium and ceiling beams.
    d.rectangle((0, 0, W, 380), fill=(19, 27, 43, 255))
    for x in range(-100, W+100, 180):
        d.polygon([(x, 0), (x+70, 0), (x+230, 380), (x+170, 380)], fill=(79, 105, 133, 85))
    d.line((0, 370, W, 370), fill=(177, 191, 205, 130), width=8)
    # Upper-level balcony and glass rail.
    d.rectangle((0, 385, W, 610), fill=(48, 61, 80, 255))
    d.rectangle((0, 570, W, 594), fill=(188, 203, 216, 190))
    for x in range(0, W, 90):
        d.line((x, 390, x, 570), fill=(130, 158, 181, 75), width=3)
    # Shopfronts with warm displays and clear central aisle.
    for x, color, label in [(35, (119, 62, 77, 255), "FASHION"), (735, (52, 91, 111, 255), "STYLE")]:
        d.rounded_rectangle((x, 625, x+310, 1230), radius=18, fill=(19, 25, 37, 255), outline=(174, 190, 205, 190), width=6)
        d.rectangle((x+18, 650, x+292, 1180), fill=color)
        d.rectangle((x+28, 675, x+282, 1140), fill=(25, 34, 48, 255))
        d.rounded_rectangle((x+55, 620, x+255, 680), radius=10, fill=(225, 190, 130, 255))
        d.text((x+85, 638), label, fill=(42, 35, 31, 255))
        for wx in range(x+45, x+275, 60):
            d.line((wx, 690, wx, 1125), fill=(117, 145, 166, 100), width=3)
    # Featured dress window on the left: mannequin, dress and warm spotlight.
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((55, 670, 405, 1170), fill=(255, 207, 139, 75))
    base = Image.alpha_composite(base, glow.filter(ImageFilter.GaussianBlur(55)))
    d = ImageDraw.Draw(base, "RGBA")
    d.ellipse((160, 735, 225, 800), fill=(221, 185, 151, 255))
    d.rectangle((183, 795, 202, 865), fill=(205, 205, 197, 255))
    d.polygon([(174, 840), (210, 840), (255, 1050), (130, 1050)], fill=(167, 70, 104, 255), outline=(244, 199, 190, 255))
    d.line((190, 850, 153, 1030), fill=(239, 180, 190, 190), width=5)
    d.line((198, 850, 232, 1030), fill=(239, 180, 190, 190), width=5)
    d.rectangle((185, 1050, 201, 1110), fill=(179, 184, 189, 255))
    d.ellipse((145, 1100, 245, 1120), fill=(20, 24, 33, 180))
    # Floor with perspective tiles and soft reflections.
    d.polygon([(0, 1240), (W, 1240), (W, H), (0, H)], fill=(83, 91, 104, 255))
    for y in (1300, 1390, 1510, 1670, 1850):
        d.line((0, y, W, y), fill=(184, 190, 197, 65), width=3)
    for x in range(-500, 1600, 180):
        d.line((540, 1220, x, H), fill=(184, 190, 197, 55), width=3)
    for x in (120, 510, 900):
        d.ellipse((x-80, 1260, x+80, 1335), fill=(244, 197, 137, 22))
    bg_path = ASSET_DIR / "mall_background.png"
    base.convert("RGB").save(bg_path, quality=95)
    # Foreground glass reflections softly frame the characters without obscuring them.
    fg = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    fd = ImageDraw.Draw(fg)
    fd.polygon([(0, 600), (80, 600), (340, 1230), (270, 1230)], fill=(204, 225, 238, 18))
    fd.polygon([(930, 590), (1080, 590), (820, 1230), (760, 1230)], fill=(204, 225, 238, 16))
    fg_path = ASSET_DIR / "mall_glass_reflections.png"
    fg.save(fg_path, optimize=True)
    return bg_path.relative_to(ROOT).as_posix(), fg_path.relative_to(ROOT).as_posix()


def _set_timeline(sprite: dict, character_id: str) -> None:
    # Both characters walk in sync, then stop; Ayan turns toward Naziya,
    # while Naziya shifts her gaze/upper body toward the displayed dress.
    start_x = 405 if character_id == "ayan" else 670
    end_x = start_x + (54 if character_id == "ayan" else 48)
    sprite.update({
        "x": start_x, "y": 1430, "scale": 1.25,
        "keyframes": [
            {"time": 0.0, "x": start_x, "y": 1430, "scale": 1.25},
            {"time": 2.0, "x": end_x, "y": 1420, "scale": 1.25},
            {"time": 2.35, "x": end_x, "y": 1430, "scale": 1.25},
            {"time": 8.0, "x": end_x, "y": 1430, "scale": 1.25},
        ],
        "easing": "smoothstep",
    })
    # Freeze the gait after the stop and use subtle torso/head turns.
    motion = sprite.get("part_motion", {})
    for part_id, channel in motion.items():
        keys = channel.get("keyframes")
        if not keys:
            continue
        # Preserve the complete generated gait through the 2.0s stop.
        # Freeze from the last in-walk pose instead of replacing the walk cycle
        # with a single linear interpolation between its first and final samples.
        walk_keys = [dict(key) for key in keys if float(key.get("time", 0)) <= 2.0]
        if not walk_keys:
            walk_keys = [dict(keys[0])]
        stop_pose = {k: v for k, v in walk_keys[-1].items() if k != "time"}
        walk_keys.append({"time": 2.35, **stop_pose})
        walk_keys.append({"time": 8.0, **stop_pose})
        channel["keyframes"] = walk_keys
    if character_id == "ayan":
        motion["head"] = {"keyframes": [
            {"time": 0.0, "rotation": 0}, {"time": 3.0, "rotation": -7},
            {"time": 4.8, "rotation": -5}, {"time": 8.0, "rotation": 0}]}
        motion["torso"] = {"keyframes": [
            {"time": 0.0, "rotation": 0}, {"time": 2.2, "rotation": 0},
            {"time": 3.2, "rotation": -3}, {"time": 8.0, "rotation": 0}]}
    else:
        motion["head"] = {"keyframes": [
            {"time": 0.0, "rotation": 0}, {"time": 2.4, "rotation": 4},
            {"time": 3.2, "rotation": 8}, {"time": 6.2, "rotation": 6},
            {"time": 8.0, "rotation": 0}]}
        motion["left_upper_arm"] = {"keyframes": [
            {"time": 0.0, "rotation": 0}, {"time": 2.2, "rotation": 0},
            {"time": 3.1, "rotation": -12}, {"time": 5.8, "rotation": -8},
            {"time": 8.0, "rotation": 0}]}
    sprite["part_motion"] = motion
    sprite["part_states"] = {
        "eyelids": [{"time": 0, "state": "open"}, {"time": 3.1, "state": "half"},
                    {"time": 3.2, "state": "closed"}, {"time": 3.28, "state": "open"}]
    }


def build_project() -> Path:
    background, foreground = build_mall_background()
    source = {
        "title": "Ayan & Naziya — Mall Shopping",
        "fps": FPS, "aspect_ratio": "9:16",
        "characters": {
            "ayan": {"display_name": "Ayan", "identity_lock": True,
                     "description": "young Indian anime man, warm medium skin, neat dark side-swept hair, expressive brown eyes, navy casual overshirt over ivory tee, charcoal trousers, clean white sneakers"},
            "naziya": {"display_name": "Naziya", "identity_lock": True,
                       "description": "young Indian anime woman, warm medium skin, long dark brown hair with soft bangs, expressive brown eyes, teal kurti with cream details, rose scarf, light trousers, white sneakers"}
        },
        "scenes": [{
            "id": "ayan_naziya_mall_shopping", "duration_seconds": DURATION,
            "visual_description": "bright modern shopping mall with fashion storefront and glass atrium",
            "background_description": "modern indoor shopping mall",
            "action": "Ayan and Naziya walk together, stop at a dress display and smile",
            "emotion": "curious and happy",
            "character_ids": ["ayan", "naziya"],
        }]
    }
    project = build_image_less_project(source, ROOT)
    scene = project["scenes"][0]
    scene["background"] = background
    scene["background_layers"] = [{"asset": foreground, "depth": 0.82, "x": 0, "y": 0, "scale": 1}]
    scene["camera"] = {"zoom": 1.0, "parallax_pixels": 8, "keyframes": [
        {"time": 0, "x": 0, "y": 0, "zoom": 1.0},
        {"time": 8, "x": -12, "y": -5, "zoom": 1.045}]}
    scene["sprites"][0]["x"] = 405
    scene["sprites"][1]["x"] = 670
    for sprite in scene["sprites"]:
        _set_timeline(sprite, sprite["character_id"])
    project["title"] = source["title"]
    project["fps"] = FPS
    project["aspect_ratio"] = "9:16"
    project["scene_metadata"] = {
        "storyboard_beats": [
            {"start": 0, "end": 2.0, "beat": "Ayan and Naziya walk through the mall"},
            {"start": 2.0, "end": 3.2, "beat": "Naziya notices the dress and slows to a stop"},
            {"start": 3.2, "end": 5.8, "beat": "Naziya gestures toward the dress; Ayan smiles"},
            {"start": 5.8, "end": 8.0, "beat": "They turn together toward the shop"},
        ],
        "character_identity_locks": ["ayan", "naziya"],
        "render_style": "original procedural 2D anime-inspired art; local assets only",
    }
    target = ROOT / "ayan_naziya_mall_scene.json"
    target.write_text(json.dumps(project, ensure_ascii=False, indent=2), encoding="utf-8")
    return target


if __name__ == "__main__":
    path = build_project()
    print(json.dumps({"project": str(path), "duration": DURATION, "fps": FPS,
                      "frames": int(DURATION * FPS), "characters": ["ayan", "naziya"]}, indent=2))
