"""Build a 48-second Pratu & Rutuja college-to-cafeteria demo.

All artwork is generated locally with Pillow and the owned UNTRACED 2D rig,
vehicle and renderer modules. No hosted image/video API or paid credits.
"""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from untraced_2d_engine.engine import encode_video, render_project
from untraced_2d_engine.procedural_art import build_image_less_project
from untraced_2d_engine.cinematic_finish import finish_college_plate
from untraced_2d_engine.open_source_pipeline import OpenSourceToolError, render_blender_environment

FPS = 60
RENDER_FPS = 60  # Native 60 fps; every output frame is rendered by the owned engine.
SIZE = (1080, 1920)
DURATIONS = (10.0, 5.0, 7.0, 10.0, 12.0, 4.0)
TOTAL_DURATION = sum(DURATIONS)
CHARACTERS = {
    "pratu": {
        "display_name": "Pratu",
        "identity_lock": True,
        "description": (
            "young Indian anime man, warm medium skin, neat dark side-swept hair, "
            "expressive brown eyes, navy casual overshirt over ivory t-shirt, "
            "charcoal trousers, clean white sneakers"
        ),
    },
    "rutuja": {
        "display_name": "Rutuja",
        "identity_lock": True,
        "description": (
            "young Indian anime woman, warm medium skin, long dark brown hair "
            "with soft bangs, expressive brown eyes, teal kurti with cream details, "
            "rose dupatta, light trousers, white sneakers"
        ),
    },
}

BEATS = [
    ("college_ride", DURATIONS[0], "college road, trees and morning sunlight",
     "Pratu and Rutuja ride together on a motorcycle toward college", "happy"),
    ("college_arrival", DURATIONS[1], "college gate and motorcycle parking",
     "the motorcycle slows down and stops safely outside the college cafeteria", "excited"),
    ("walk_to_cafe", DURATIONS[2], "college campus walkway with trees and students",
     "Pratu and Rutuja get off the parked motorcycle and walk side by side toward the cafeteria", "cheerful walk"),
    ("cafe_counter", DURATIONS[3], "warm college cafeteria counter with menu board",
     "Pratu and Rutuja order coffee at the cafeteria counter and exchange a smile", "warm smile"),
    ("cafe_talk", DURATIONS[4], "college cafeteria tables, windows and warm pendant lights",
     "Pratu and Rutuja enjoy coffee and talk together at a cafeteria table", "happy and thoughtful"),
    ("college_end", DURATIONS[5], "college cafeteria entrance in golden afternoon light",
     "Pratu and Rutuja leave the cafeteria together with a quiet smile", "content"),
]


def _gradient(top: tuple[int, int, int], bottom: tuple[int, int, int]) -> Image.Image:
    width, height = SIZE
    image = Image.new("RGB", SIZE)
    pixels = image.load()
    for y in range(height):
        t = y / max(1, height - 1)
        color = tuple(round(top[i] * (1 - t) + bottom[i] * t) for i in range(3))
        for x in range(width):
            pixels[x, y] = color
    return image


def build_college_background(kind: str, output_dir: Path) -> str:
    """Draw deterministic campus/cafeteria plates with depth and perspective."""
    output_dir.mkdir(parents=True, exist_ok=True)
    # Prefer a real Blender 3D environment plate when Blender is installed.
    # Hosted workers without Blender explicitly fall back to the local Pillow plate.
    blender_path = output_dir / f"{kind}_blender.png"
    try:
        render_blender_environment(kind, blender_path)
        image = Image.open(blender_path).convert("RGB")
        image = finish_college_plate(image, kind)
        path = output_dir / f"{kind}_background.png"
        image.save(path, optimize=True)
        return path.relative_to(output_dir.parents[1]).as_posix()
    except OpenSourceToolError:
        pass
    if kind in ("college_ride", "college_arrival", "walk_to_cafe", "college_end"):
        image = _gradient((115, 166, 202), (232, 208, 163))
        draw = ImageDraw.Draw(image, "RGBA")
        # Distant campus buildings and a clear central entrance.
        draw.rectangle((0, 570, 1080, 1110), fill=(202, 194, 174, 255))
        draw.rectangle((250, 300, 830, 1030), fill=(218, 213, 198, 255), outline=(105, 121, 128, 255), width=12)
        draw.polygon([(210, 315), (540, 125), (870, 315)], fill=(91, 111, 125, 255))
        draw.rectangle((440, 560, 640, 1035), fill=(61, 79, 91, 255))
        draw.rectangle((285, 410, 415, 630), fill=(103, 149, 171, 220))
        draw.rectangle((665, 410, 795, 630), fill=(103, 149, 171, 220))
        draw.text((390, 345), "COLLEGE", fill=(37, 56, 66, 255))
        # Trees frame the campus entrance.
        for x, y, radius in ((90, 500, 180), (970, 470, 190), (170, 750, 115), (900, 760, 120)):
            draw.rectangle((x - 18, y, x + 18, 1130), fill=(93, 69, 48, 255))
            draw.ellipse((x-radius, y-radius, x+radius, y+radius), fill=(53, 103, 76, 235))
            draw.ellipse((x-radius*.72, y-radius*.8, x+radius*.55, y+radius*.35), fill=(74, 131, 91, 185))
        # Side-travel road plane: the bike is authored in side profile and moves
        # left-to-right, so the road perspective must recede to the right rather
        # than point toward the camera (which made the bike look sideways on-road).
        draw.polygon([(0, 1740), (1080, 1300), (1080, 1920), (0, 1920)], fill=(67, 77, 82, 255))
        draw.line((0, 1740, 1080, 1300), fill=(216, 213, 194, 190), width=8)
        draw.line((0, 1910, 1080, 1900), fill=(216, 213, 194, 110), width=5)
        # Broken lane marks narrow toward the right-hand vanishing point.
        for x in (120, 340, 560, 760, 920):
            y = int(1740 - (440 * x / 1080))
            mark_w = max(10, int(48 * (1 - x / 1250)))
            draw.polygon([(x, y+115), (x+mark_w, y+111), (x+mark_w+8, y+125), (x+8, y+130)],
                         fill=(239, 226, 183, 180))
        # Pavement texture seams follow the same travel direction.
        for x in (180, 430, 680, 900):
            y = int(1740 - (440 * x / 1080))
            draw.line((x, y+155, x+70, 1920), fill=(164, 169, 164, 24), width=2)
        if kind in ("college_arrival", "walk_to_cafe", "college_end"):
            # A compact roadside sign avoids reading as a bench behind the walking pair.
            draw.rounded_rectangle((805, 1055, 1035, 1135), radius=16,
                                   fill=(28, 54, 65, 230), outline=(232, 211, 160, 220), width=4)
            draw.text((833, 1083), "CAFETERIA", fill=(255, 239, 207, 255))
        if kind == "college_end":
            draw.rounded_rectangle((365, 1785, 715, 1860), radius=18,
                                   fill=(9, 14, 23, 220), outline=(205, 165, 94, 230), width=3)
            try:
                logo_font = ImageFont.truetype("DejaVuSans-Bold.ttf", 38)
            except OSError:
                logo_font = ImageFont.load_default()
            draw.text((405, 1802), "UNTRACED", font=logo_font, fill=(237, 205, 145, 255))
    else:
        image = _gradient((80, 112, 133), (226, 198, 155))
        draw = ImageDraw.Draw(image, "RGBA")
        # Interior walls, windows, counter and pendant lights.
        draw.rectangle((0, 0, 1080, 1120), fill=(39, 54, 65, 255))
        for x in (70, 365, 700):
            draw.rounded_rectangle((x, 180, x+245, 760), radius=18, fill=(105, 151, 169, 190), outline=(207, 214, 201, 220), width=8)
            draw.line((x+122, 188, x+122, 750), fill=(211, 222, 218, 130), width=5)
            draw.line((x+8, 470, x+236, 470), fill=(211, 222, 218, 130), width=5)
        draw.rectangle((0, 800, 1080, 1130), fill=(102, 68, 49, 255))
        draw.rectangle((0, 800, 1080, 850), fill=(190, 142, 93, 255))
        draw.rounded_rectangle((265, 330, 815, 470), radius=20, fill=(24, 33, 39, 235), outline=(220, 184, 128, 220), width=6)
        draw.text((405, 378), "CAMPUS CAFE", fill=(255, 226, 181, 255))
        for x in (230, 540, 850):
            draw.line((x, 0, x, 175), fill=(37, 40, 44, 255), width=8)
            draw.ellipse((x-48, 150, x+48, 235), fill=(255, 207, 130, 230))
            halo = Image.new("RGBA", SIZE, (0, 0, 0, 0))
            ImageDraw.Draw(halo).ellipse((x-125, 170, x+125, 430), fill=(255, 194, 111, 45))
            image = Image.alpha_composite(image.convert("RGBA"), halo.filter(ImageFilter.GaussianBlur(48))).convert("RGB")
            draw = ImageDraw.Draw(image, "RGBA")
        # Floor and table silhouettes.
        draw.rectangle((0, 1130, 1080, 1920), fill=(82, 78, 72, 255))
        for x in (150, 540, 930):
            draw.ellipse((x-155, 1350, x+155, 1440), fill=(115, 76, 49, 255))
            draw.rectangle((x-12, 1430, x+12, 1690), fill=(49, 44, 41, 255))
            draw.ellipse((x-185, 1660, x+185, 1740), fill=(32, 37, 41, 90))
        if kind == "cafe_talk":
            # Two hot coffees on the central table, with visible handles and dark coffee.
            for x in (465, 600):
                draw.rounded_rectangle((x, 1305, x+48, 1372), radius=8,
                                       fill=(239, 230, 213, 255), outline=(91, 67, 51, 255), width=3)
                draw.arc((x+36, 1320, x+72, 1360), 270, 90, fill=(239, 230, 213, 255), width=6)
                draw.ellipse((x+6, 1308, x+42, 1320), fill=(93, 57, 38, 255))
        # Coffee cups on the serving counter.
        for x in (390, 650):
            draw.rounded_rectangle((x, 760, x+58, 835), radius=9, fill=(239, 229, 210, 255), outline=(90, 66, 50, 255), width=3)
            draw.arc((x+42, 775, x+80, 820), 270, 90, fill=(239, 229, 210, 255), width=7)
            draw.ellipse((x+8, 765, x+50, 777), fill=(92, 57, 39, 255))
    image = finish_college_plate(image, kind)
    path = output_dir / f"{kind}_background.png"
    image.save(path, optimize=True)
    return path.relative_to(output_dir.parents[1]).as_posix()


def build_motorcycle_rider_pair(output_dir: Path) -> str:
    """Draw two distinct side-profile riders sized to sit naturally on the motorcycle."""
    output_dir.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGBA", (520, 420), (0, 0, 0, 0))
    d = ImageDraw.Draw(image, "RGBA")
    outline = (31, 37, 48, 255)
    skin = (190, 125, 91, 255)
    skin_light = (218, 158, 120, 255)
    hair_pratu = (42, 29, 25, 255)
    hair_rutuja = (82, 49, 37, 255)
    navy = (32, 57, 91, 255)
    navy_light = (48, 78, 116, 255)
    teal = (25, 132, 127, 255)
    teal_light = (43, 159, 151, 255)
    rose = (177, 91, 111, 255)
    ivory = (235, 226, 206, 255)
    pants = (45, 57, 76, 255)
    white = (235, 238, 239, 255)

    # Rutuja rides pillion behind Pratu; her long hair and rose dupatta trail back.
    d.polygon([(58, 78), (65, 36), (101, 12), (145, 18), (174, 55),
               (168, 135), (151, 209), (119, 235), (93, 188), (75, 132)],
              fill=hair_rutuja, outline=outline)
    d.ellipse((91, 42, 173, 142), fill=skin, outline=outline, width=4)
    d.polygon([(160, 88), (184, 103), (164, 115)], fill=skin_light, outline=outline)
    d.ellipse((145, 76, 157, 89), fill=(248, 246, 234, 255))
    d.ellipse((150, 78, 156, 88), fill=(34, 35, 42, 255))
    d.line((141, 69, 158, 68), fill=hair_rutuja, width=4)
    d.arc((151, 112, 174, 132), 5, 150, fill=(112, 48, 53, 255), width=3)
    d.polygon([(82, 69), (92, 30), (126, 17), (158, 36), (169, 62),
               (151, 75), (135, 56), (111, 67), (92, 92)], fill=hair_rutuja)
    d.line((105, 35, 125, 58, 149, 65), fill=(130, 83, 63, 220), width=3)

    # Teal kurti and rose scarf, angled forward with the bike's motion.
    d.polygon([(94, 139), (151, 132), (195, 168), (209, 259),
               (182, 295), (76, 287), (59, 211), (66, 166)],
              fill=teal, outline=outline)
    d.polygon([(144, 139), (169, 149), (149, 201), (177, 281),
               (149, 292), (119, 211)], fill=rose, outline=(112, 55, 73, 255))
    d.line((155, 157, 136, 208, 160, 275), fill=(226, 154, 166, 220), width=4)
    d.line((84, 185, 101, 272), fill=teal_light, width=4)
    # Her near arm reaches around the rider's waist.
    d.line((167, 166, 194, 198, 229, 221), fill=teal, width=29)
    d.line((191, 198, 231, 222), fill=skin, width=21)
    d.ellipse((221, 211, 244, 233), fill=skin_light, outline=outline, width=2)

    # Rutuja's bent legs and white sneakers rest on the pillion foot pegs.
    d.polygon([(91, 274), (145, 279), (187, 311), (169, 337),
               (121, 321), (81, 302)], fill=teal, outline=outline)
    d.polygon([(145, 309), (183, 325), (211, 354), (193, 371),
               (160, 348), (130, 331)], fill=pants, outline=outline)
    d.rounded_rectangle((183, 350, 235, 373), radius=10, fill=white, outline=outline, width=3)

    # Pratu leans slightly forward on the front seat, facing the road.
    d.ellipse((244, 38, 335, 145), fill=skin, outline=outline, width=4)
    d.polygon([(325, 85), (350, 101), (329, 116)], fill=skin_light, outline=outline)
    d.ellipse((312, 77, 324, 91), fill=(248, 246, 234, 255))
    d.ellipse((318, 79, 324, 90), fill=(30, 33, 41, 255))
    d.line((308, 69, 326, 68), fill=hair_pratu, width=4)
    d.arc((322, 116, 342, 133), 5, 150, fill=(112, 48, 53, 255), width=3)
    d.polygon([(239, 78), (241, 36), (268, 9), (309, 10), (339, 37),
               (342, 67), (324, 59), (304, 42), (280, 57), (257, 80)],
              fill=hair_pratu, outline=outline)
    d.line((257, 36, 286, 48, 321, 44), fill=(94, 65, 54, 210), width=3)

    # Navy overshirt, ivory tee and natural forward lean.
    d.polygon([(251, 139), (314, 132), (354, 164), (371, 254),
               (348, 289), (232, 284), (218, 204)],
              fill=navy, outline=outline)
    d.polygon([(276, 139), (306, 139), (319, 197), (291, 221), (267, 192)],
              fill=ivory, outline=(90, 83, 73, 255))
    d.line((250, 165, 264, 267), fill=navy_light, width=5)
    d.line((335, 166, 347, 250), fill=navy_light, width=5)

    # Arms extend to the handlebars; the hand is placed at the front grip.
    d.line((319, 158, 354, 181), fill=navy, width=32)
    d.line((352, 181, 390, 177), fill=skin, width=22)
    d.ellipse((382, 166, 405, 189), fill=skin_light, outline=outline, width=2)
    d.line((259, 162, 284, 192, 312, 204), fill=navy, width=27)
    d.line((310, 204, 342, 207), fill=skin, width=19)
    d.ellipse((334, 197, 355, 217), fill=skin_light, outline=outline, width=2)

    # Driver's knees bend around the tank; feet stay close to the foot pegs.
    d.polygon([(239, 267), (294, 273), (335, 308), (312, 333),
               (268, 316), (229, 294)], fill=pants, outline=outline)
    d.polygon([(294, 306), (335, 319), (364, 349), (345, 367),
               (310, 347), (279, 327)], fill=pants, outline=outline)
    d.rounded_rectangle((337, 346, 392, 369), radius=10, fill=white, outline=outline, width=3)

    # Small garment highlights and seams keep the silhouettes readable at phone size.
    d.line((100, 163, 112, 238, 105, 270), fill=teal_light, width=3)
    d.line((260, 174, 278, 239), fill=navy_light, width=3)
    d.line((292, 286, 320, 301), fill=(93, 104, 122, 255), width=3)

    asset_path = output_dir / "motorcycle_rider_pair.png"
    image.save(asset_path, optimize=True)
    return asset_path.relative_to(output_dir.parents[1]).as_posix()


def _attach_two_up_riders(
    project: dict[str, Any], scene: dict[str, Any], duration: float, output_root: Path,
) -> None:
    """Replace the generic driver with a locally drawn, side-profile Pratu/Rutuja pair."""
    sprites = scene.get("sprites", [])
    vehicle_sprite = next((item for item in sprites if item.get("motion_model") == "automotive_wheel_kinematics"), None)
    if vehicle_sprite is None:
        raise RuntimeError("The college ride scene did not compile a motorcycle rig.")
    vehicle_key = vehicle_sprite["character_id"]
    vehicle = project["characters"][vehicle_key]
    original = vehicle["rig"]
    frame_parts = [part for part in original if part["id"] == "body"]
    wheel_parts = [part for part in original if part["id"].startswith("wheel_")]
    rider_asset = build_motorcycle_rider_pair(output_root / "assets" / "college_demo")
    vehicle["rig"] = frame_parts + [
        {
            "id": "riders",
            "asset": rider_asset,
            "parent": "body",
            "x": 0,
            "y": 35,
            "pivot": [260, 390],
            "idle_motion": {"frequency_hz": 0.8, "rotation_amplitude": 0.8},
        }
    ] + wheel_parts
    base_motion = vehicle_sprite.get("part_motion") or {}
    vehicle_sprite["part_motion"] = {
        key: value for key, value in base_motion.items()
        if key in {"body", "wheel_0", "wheel_1"}
    }
    vehicle_sprite["part_motion"]["riders"] = {
        "keyframes": [
            {"time": 0, "rotation": 0},
            {"time": duration * 0.5, "rotation": 1.0},
            {"time": duration, "rotation": 0},
        ],
        "easing": "smoothstep",
    }
    vehicle_sprite["part_states"] = {}
    scene["sprites"] = [vehicle_sprite]
    vehicle_sprite["x"] = 540
    vehicle_sprite["y"] = 1510
    vehicle_sprite["scale"] = 1.18
    vehicle_sprite["keyframes"] = [
        {"time": 0, "x": 510, "y": 1510, "scale": 1.18},
        {"time": duration, "x": 590, "y": 1477, "scale": 1.18},
    ]

def _position_characters(scene: dict[str, Any], duration: float, mode: str) -> None:
    sprites = {sprite.get("character_id"): sprite for sprite in scene.get("sprites", [])}
    for character_id, start_x, end_x in (
        ("pratu", 385, 475),
        ("rutuja", 650, 740),
    ):
        sprite = sprites.get(character_id)
        if sprite is None:
            raise RuntimeError(f"Missing compiled character sprite: {character_id}")
        sprite["x"] = start_x
        sprite["y"] = 1600 if mode == "sit" else 1410
        sprite["scale"] = 1.0 if mode == "sit" else 1.12
        if mode == "walk":
            sprite["keyframes"] = [
                {"time": 0, "x": start_x, "y": 1410, "scale": 1.12},
                {"time": duration * .72, "x": end_x, "y": 1400, "scale": 1.12},
                {"time": duration, "x": end_x, "y": 1410, "scale": 1.12},
            ]
        elif mode == "sit":
            sprite["keyframes"] = [
                {"time": 0, "x": start_x, "y": 1600, "scale": 1.0},
                {"time": duration, "x": start_x, "y": 1600, "scale": 1.0},
            ]
        else:
            sprite["keyframes"] = [
                {"time": 0, "x": start_x, "y": 1410, "scale": 1.12},
                {"time": duration, "x": start_x, "y": 1410, "scale": 1.12},
            ]
        sprite["part_motion"]["head"] = {
            "keyframes": [
                {"time": 0, "rotation": 0},
                {"time": duration * .42, "rotation": -5 if character_id == "pratu" else 6},
                {"time": duration * .7, "rotation": 3 if character_id == "pratu" else -3},
                {"time": duration, "rotation": 0},
            ],
            "easing": "smoothstep",
        }
        if mode == "walk":
            # Keep the procedural gait readable at vertical-phone scale, without exaggerated kicks.
            for part_id in ("left_upper_arm", "right_upper_arm", "left_forearm", "right_forearm",
                            "left_thigh", "right_thigh", "left_shin", "right_shin",
                            "left_foot", "right_foot"):
                channel = sprite["part_motion"].get(part_id, {})
                for keyframe in channel.get("keyframes", []):
                    if "rotation" in keyframe:
                        keyframe["rotation"] = round(float(keyframe["rotation"]) * 0.62, 3)
        if mode == "sit":
            # Bent knees and forward-leaning forearms create a readable seated pose.
            for part_id, rotation in {
                "left_thigh": -68, "right_thigh": -68,
                "left_shin": 68, "right_shin": 68,
                "left_upper_arm": 18, "right_upper_arm": -18,
                "left_forearm": -22, "right_forearm": 22,
            }.items():
                sprite["part_motion"][part_id] = {
                    "keyframes": [
                        {"time": 0, "rotation": rotation},
                        {"time": duration, "rotation": rotation},
                    ],
                    "easing": "smoothstep",
                }
        sprite["part_states"] = {
            "eyelids": [
                {"time": 0, "state": "open"},
                {"time": duration * .52, "state": "half"},
                {"time": duration * .52 + .08, "state": "closed"},
                {"time": duration * .52 + .16, "state": "open"},
            ],
        }


def build_project(output_dir: str | Path) -> Path:
    out = Path(output_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    source = {
        "title": "Pratu & Rutuja — College Bike Ride to Cafeteria",
        "fps": FPS,
        "aspect_ratio": "9:16",
        "characters": copy.deepcopy(CHARACTERS),
        "scenes": [
            {
                "id": scene_id,
                "duration_seconds": duration,
                "visual_description": background,
                "background_description": background,
                "action": action,
                "emotion": emotion,
                "character_ids": ["pratu", "rutuja"],
                "vehicle_speed_mps": 7.0 if scene_id == "college_ride" else 0.001,
            }
            for scene_id, duration, background, action, emotion in BEATS
        ],
    }
    project = build_image_less_project(source, out)
    project["title"] = source["title"]
    project["fps"] = FPS
    project["aspect_ratio"] = "9:16"
    elapsed = 0.0
    metadata = []
    for index, (scene, beat) in enumerate(zip(project["scenes"], BEATS)):
        scene_id, duration, background_description, action, emotion = beat
        scene["background"] = build_college_background(scene_id, out / "assets" / "college_demo")
        scene["camera"] = {
            "zoom": 1.0,
            "parallax_pixels": 7 if index in (0, 2) else 3,
            "keyframes": [
                {"time": 0, "x": 0, "y": 0, "zoom": 1.0},
                {"time": duration, "x": -8 if index % 2 == 0 else 8, "y": -5, "zoom": 1.035},
            ],
        }
        scene["color_design"] = {"ambient_rgb": [1.04, 1.01, 0.96]}
        scene["lighting"] = {
            "sources": [
                {"position": [0.18, 0.18], "color": [255, 218, 160], "radius": 0.42, "intensity": 0.24},
                {"position": [0.82, 0.38], "color": [255, 190, 125], "radius": 0.28, "intensity": 0.16},
            ]
        }
        if index == 0:
            _attach_two_up_riders(project, scene, duration, out)
        else:
            mode = "walk" if scene_id == "walk_to_cafe" else ("sit" if scene_id == "cafe_talk" else "idle")
            _position_characters(scene, duration, mode)
            if scene_id == "walk_to_cafe":
                # The motorcycle remains parked off-camera after the characters dismount.
                scene["sprites"] = [s for s in scene["sprites"] if s.get("motion_model") != "automotive_wheel_kinematics"]
            if scene_id == "college_arrival":
                # Keep the parked bike in frame without the generic rider.
                vehicle_sprite = next((s for s in scene["sprites"] if s.get("motion_model") == "automotive_wheel_kinematics"), None)
                if vehicle_sprite:
                    vehicle_key = vehicle_sprite["character_id"]
                    rig = project["characters"][vehicle_key]["rig"]
                    project["characters"][vehicle_key]["rig"] = [p for p in rig if p["id"] in ("body", "wheel_0", "wheel_1")]
                    vehicle_sprite["x"], vehicle_sprite["y"], vehicle_sprite["scale"] = 790, 1400, 0.9
                    vehicle_sprite["keyframes"] = [
                        {"time": 0, "x": 790, "y": 1400, "scale": 0.9},
                        {"time": duration, "x": 790, "y": 1400, "scale": 0.9},
                    ]
                    vehicle_sprite["part_motion"] = {}
                    scene["sprites"] = [s for s in scene["sprites"] if s is not vehicle_sprite] + [vehicle_sprite]
        if index in (0, 1):
            scene.setdefault("effects", {})["glow"] = [
                {"x_ratio": 0.82, "y_ratio": 0.28, "radius": 150, "period": 4.0, "opacity": 28,
                 "color": [255, 222, 169]}
            ]
        if scene_id in ("cafe_counter", "cafe_talk"):
            scene["lighting"]["sources"][1]["intensity"] = 0.34
        scene["subtitle"] = False
        metadata.append({
            "start": round(elapsed, 3),
            "end": round(elapsed + duration, 3),
            "scene": scene_id,
            "action": action,
        })
        elapsed += duration
    project["scene_metadata"] = {
        "storyboard_beats": metadata,
        "character_identity_locks": ["pratu", "rutuja"],
        "render_style": "original procedural 2D anime-cinematic artwork; local-only assets",
        "provider": "none",
    }
    project_path = out / "pratu_rutuja_college_scene.json"
    project_path.write_text(json.dumps(project, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return project_path


def build_demo(output_dir: str | Path, fps: int = FPS) -> dict[str, Any]:
    if int(fps) != FPS:
        raise ValueError("The approved demo timeline is fixed at native 60 FPS.")
    out = Path(output_dir).resolve()
    project_path = build_project(out)
    frames_dir = out / "frames"
    render = render_project(project_path, frames_dir, aspect="9:16", fps=RENDER_FPS)
    expected_frames = round(TOTAL_DURATION * RENDER_FPS)
    if render.get("frames") != expected_frames:
        raise RuntimeError(f"Expected {expected_frames} rendered frames, got {render.get('frames')}")
    video_path = out / "pratu_rutuja_college_demo.mp4"
    encode_video(frames_dir, video_path, fps=FPS)
    if not video_path.is_file() or video_path.stat().st_size == 0:
        raise RuntimeError("FFmpeg did not create the final native 60 fps MP4.")
    return {
        "project": str(project_path),
        "render": render,
        "video": str(video_path),
        "video_bytes": video_path.stat().st_size,
        "duration_seconds": TOTAL_DURATION,
        "fps": FPS,
        "render_fps": RENDER_FPS,
        "rendered_frames": expected_frames,
        "output_frames": round(TOTAL_DURATION * FPS),
        "image_provider": "none",
        "characters": ["Pratu", "Rutuja"],
    }


if __name__ == "__main__":
    destination = sys.argv[1] if len(sys.argv) > 1 else str(ROOT / "pratu_rutuja_demo_output")
    print(json.dumps(build_demo(destination), ensure_ascii=False, indent=2))
