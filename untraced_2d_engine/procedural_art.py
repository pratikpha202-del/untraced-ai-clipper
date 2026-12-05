"""Deterministic, image-provider-free scene artwork for the owned 2D renderer.

This creates original procedural backgrounds and reusable character illustrations from
structured scene descriptions. It is a stylized fallback, not a generative image model.
"""
from __future__ import annotations

import hashlib
import math
import re
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFilter

from .biomechanics import biomechanical_walk_keyframes
from .anatomy import build_anatomical_rig, physiology_part_motion
from .color_design import resolve_character_palette
from .environment import derive_environment, weather_effects, apply_environment_to_background
from .automotive import detect_vehicle_type, build_vehicle_rig, vehicle_part_motion, motorcycle_cornering_dynamics, VEHICLE_SPECS

SIZE = (540, 960)


def _palette(seed: str) -> tuple[tuple[int, int, int], tuple[int, int, int], tuple[int, int, int]]:
    digest = hashlib.sha256(seed.encode("utf-8")).digest()
    hair = (24 + digest[0] % 45, 22 + digest[1] % 38, 32 + digest[2] % 45)
    coat = (28 + digest[3] % 55, 42 + digest[4] % 65, 65 + digest[5] % 75)
    skin = (185 + digest[6] % 35, 126 + digest[7] % 35, 98 + digest[8] % 30)
    return hair, coat, skin


def _background(description: str, path: Path, scene_id: str) -> None:
    text = description.lower()
    night = any(word in text for word in ("night", "dark", "midnight", "रात्र", "अंधार"))
    rain = any(word in text for word in ("rain", "rainy", "storm", "पाऊस", "पावस"))
    train = any(word in text for word in ("train", "rail", "station", "platform", "रेल्वे", "स्टेशन"))
    fog = any(word in text for word in ("fog", "mist", "धुक"))
    path.parent.mkdir(parents=True, exist_ok=True)
    w, h = SIZE
    top = (8, 15, 31) if night else (74, 111, 145)
    bottom = (25, 35, 54) if night else (177, 190, 194)
    im = Image.new("RGB", (w, h))
    pixels = im.load()
    for y in range(h):
        t = y / max(1, h - 1)
        color = tuple(round(top[i] * (1 - t) + bottom[i] * t) for i in range(3))
        for x in range(w):
            pixels[x, y] = color
    d = ImageDraw.Draw(im, "RGBA")
    # Distant hills/buildings establish a readable environment silhouette.
    if train:
        d.polygon([(0, 530), (75, 430), (170, 510), (270, 405), (390, 500), (540, 420), (540, 720), (0, 720)], fill=(19, 31, 48, 235))
        for x in (45, 175, 355, 465):
            d.rectangle((x, 465, x + 42, 590), fill=(17, 24, 38, 235))
            d.rectangle((x + 9, 485, x + 17, 502), fill=(230, 185, 115, 180))
        d.rectangle((0, 690, w, 960), fill=(22, 29, 42, 255))
        # Rails and sleepers recede toward the vanishing point.
        d.line((170, 960, 245, 675), fill=(147, 157, 166, 230), width=5)
        d.line((380, 960, 295, 675), fill=(147, 157, 166, 230), width=5)
        for y in range(730, 970, 34):
            half = (y - 660) * 0.72
            d.line((270-half, y, 270+half, y), fill=(91, 91, 93, 210), width=4)
    else:
        night_room = night and any(word in text for word in (
            "room", "bedroom", "window", "texting", "phone", "खिडकी", "कमरा"
        ))
        if night_room:
            # Layered bedroom interior: window, distant bokeh skyline, curtains,
            # bedside furniture and a warm practical lamp. Rain is also animated
            # by the engine's scene effects, while these glass trails add depth.
            d.rectangle((0, 0, w, h), fill=(17, 22, 39, 255))
            d.rectangle((0, 0, w, 610), fill=(21, 28, 48, 255))
            d.rounded_rectangle((34, 112, 506, 600), radius=12,
                                fill=(7, 14, 30, 255), outline=(94, 108, 133, 255), width=8)
            d.rectangle((48, 126, 492, 586), fill=(9, 20, 40, 255))
            # Distant apartment silhouettes and warm/cool window bokeh.
            for i, (bx, by, bw, bh) in enumerate(((55, 330, 72, 250), (145, 270, 90, 310),
                                                   (260, 350, 78, 230), (352, 292, 125, 290))):
                d.rectangle((bx, by, bx+bw, by+bh), fill=(13, 23, 42, 255))
                for wy in range(by+18, by+bh-10, 34):
                    for wx in range(bx+12, bx+bw-8, 22):
                        if (wx + wy + i) % 3:
                            col = (226, 177, 123, 145) if (wx+wy) % 2 else (100, 157, 205, 130)
                            d.rounded_rectangle((wx, wy, wx+6, wy+12), radius=2, fill=col)
            # Moon haze and reflected city lights.
            moon = Image.new("RGBA", SIZE, (0, 0, 0, 0))
            md = ImageDraw.Draw(moon)
            md.ellipse((365, 150, 440, 225), fill=(178, 205, 238, 105))
            im = Image.alpha_composite(im.convert("RGBA"), moon.filter(ImageFilter.GaussianBlur(28)))
            d = ImageDraw.Draw(im, "RGBA")
            d.line((270, 126, 270, 586), fill=(125, 143, 170, 180), width=5)
            d.line((48, 360, 492, 360), fill=(125, 143, 170, 145), width=4)
            # Curtains frame the rain-covered glass.
            d.polygon([(20, 92), (104, 110), (118, 620), (38, 650)], fill=(48, 38, 62, 245))
            d.polygon([(520, 92), (438, 110), (422, 620), (502, 650)], fill=(48, 38, 62, 245))
            for i in range(36):
                x = 58 + (i * 83) % 420
                y = 145 + (i * 137) % 420
                d.line((x, y, x-5, y+28), fill=(170, 205, 232, 115), width=2)
                d.ellipse((x-2, y+26, x+2, y+34), fill=(195, 218, 238, 105))
            # Interior floor, bed and bedside table.
            d.rectangle((0, 690, w, h), fill=(18, 21, 34, 255))
            d.polygon([(0, 742), (540, 712), (540, 960), (0, 960)], fill=(26, 27, 42, 255))
            d.rectangle((330, 650, 505, 770), fill=(42, 32, 39, 255))
            d.rectangle((342, 632, 490, 670), fill=(91, 69, 71, 255))
            d.polygon([(0, 750), (245, 710), (390, 820), (390, 960), (0, 960)],
                      fill=(37, 40, 58, 255))
            # Warm bedside lamp with a soft halo.
            lamp_glow = Image.new("RGBA", SIZE, (0, 0, 0, 0))
            lg = ImageDraw.Draw(lamp_glow)
            lg.ellipse((350, 500, 540, 730), fill=(255, 173, 104, 75))
            im = Image.alpha_composite(im, lamp_glow.filter(ImageFilter.GaussianBlur(42)))
            d = ImageDraw.Draw(im, "RGBA")
            d.line((446, 620, 446, 674), fill=(202, 171, 137, 255), width=6)
            d.polygon([(414, 622), (430, 574), (464, 574), (480, 622)],
                      fill=(255, 207, 145, 235))
            d.ellipse((436, 610, 456, 630), fill=(255, 224, 174, 245))
        else:
            for i, (x, bw, bh) in enumerate(((8, 76, 300), (92, 58, 390), (160, 90, 330), (270, 68, 430), (348, 76, 350), (440, 90, 410))):
                y = h - bh
                d.rectangle((x, y, x + bw, h), fill=(8, 13, 28, 225))
                for wy in range(y + 24, h - 40, 42):
                    for wx in range(x + 12, x + bw - 8, 22):
                        if (wx + wy + i * 9) % 3:
                            d.rectangle((wx, wy, wx + 5, wy + 12), fill=(95, 150, 190, 105))
            d.rectangle((0, 720, w, h), fill=(7, 12, 24, 230))
    # Perspective road plane for vehicle scenes: clear vanishing point, road edges,
    # receding lane markers and elongated wet reflections establish depth.
    vehicle_scene = any(word in text for word in (
        "motorcycle", "motorbike", "bike", "car", "sedan", "suv", "bus",
        "truck", "highway", "road", "रस्ता", "दुचाकी", "बाईक"
    ))
    if vehicle_scene and not train:
        horizon_y = 625
        d.polygon([(245, horizon_y), (295, horizon_y), (w, h), (0, h)],
                  fill=(23, 31, 45, 255))
        d.line((245, horizon_y, 0, h), fill=(111, 130, 146, 170), width=3)
        d.line((295, horizon_y, w, h), fill=(111, 130, 146, 170), width=3)
        # Broken centre line segments shrink toward the vanishing point.
        for i, y in enumerate((670, 730, 805, 900)):
            half = 3 + (y - horizon_y) * 0.075
            length = 8 + (y - horizon_y) * 0.20
            d.polygon([(270-half, y), (270+half, y),
                       (270+half*0.55, y+length), (270-half*0.55, y+length)],
                      fill=(185, 195, 194, 155))
        # Roadside practical lights and their wet reflections.
        for x, y, radius in ((65, 700, 10), (470, 735, 13), (120, 790, 16), (420, 835, 19)):
            d.ellipse((x-radius, y-radius, x+radius, y+radius),
                      fill=(241, 183, 117, 55))
            d.ellipse((x-radius*2, y+radius*2, x+radius*2, y+radius*4),
                      fill=(185, 205, 220, 22))

    # A warm practical light and atmospheric haze.
    glow = Image.new("RGBA", SIZE, (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((325, 230, 575, 500), fill=(245, 165, 92, 75))
    im = Image.alpha_composite(im.convert("RGBA"), glow.filter(ImageFilter.GaussianBlur(65)))
    d = ImageDraw.Draw(im, "RGBA")
    d.ellipse((420, 380, 485, 445), fill=(255, 198, 128, 205))
    if fog:
        haze = Image.new("RGBA", SIZE, (0, 0, 0, 0))
        hd = ImageDraw.Draw(haze)
        for y in (440, 590, 735):
            hd.ellipse((-80, y, 620, y + 95), fill=(185, 204, 214, 48))
        im = Image.alpha_composite(im, haze.filter(ImageFilter.GaussianBlur(28)))
    if rain:
        d = ImageDraw.Draw(im, "RGBA")
        seed = int(hashlib.sha256(scene_id.encode()).hexdigest()[:8], 16)
        for i in range(150):
            x = (i * 47 + seed % w) % w
            y = (i * 83 + seed % h) % h
            d.line((x, y, x - 7, y + 22), fill=(155, 195, 225, 80), width=1)
    im.convert("RGB").save(path, quality=94)


def _character(path: Path, character_id: str, description: str, emotion: str) -> None:
    hair, coat, skin = _palette(character_id + description)
    w, h = 360, 720
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    # Ground shadow, legs and shoes.
    d.ellipse((55, 675, 305, 710), fill=(0, 0, 0, 90))
    d.polygon([(118, 470), (177, 470), (169, 654), (142, 685), (104, 677)], fill=(*coat, 255))
    d.polygon([(188, 470), (245, 470), (258, 654), (287, 680), (268, 696), (216, 682)], fill=(*coat, 255))
    d.rounded_rectangle((91, 665, 166, 705), radius=15, fill=(218, 225, 230, 255))
    d.rounded_rectangle((229, 670, 301, 710), radius=15, fill=(218, 225, 230, 255))
    # Torso, jacket panels and arms.
    d.rounded_rectangle((145, 245, 220, 335), radius=24, fill=(*skin, 255))
    d.polygon([(108, 300), (150, 278), (213, 278), (258, 306), (283, 500), (78, 500)], fill=(*coat, 255))
    d.polygon([(150, 285), (182, 330), (211, 285), (198, 420), (170, 420)], fill=(220, 220, 215, 255))
    d.line((182, 333, 182, 492), fill=(105, 128, 150, 255), width=5)
    d.polygon([(107, 315), (76, 330), (47, 480), (73, 495), (128, 370)], fill=(*coat, 255))
    d.polygon([(255, 315), (286, 335), (312, 474), (287, 491), (235, 370)], fill=(*coat, 255))
    d.ellipse((48, 474, 82, 514), fill=(*skin, 255))
    d.ellipse((278, 472, 312, 512), fill=(*skin, 255))
    # Face and hair with anime-inspired clean silhouettes.
    d.ellipse((112, 86, 151, 150), fill=(*skin, 255))
    d.ellipse((211, 86, 250, 150), fill=(*skin, 255))
    d.ellipse((126, 58, 236, 250), fill=(*skin, 255))
    d.pieslice((113, 32, 249, 205), 180, 360, fill=(*hair, 255))
    d.polygon([(119, 112), (111, 59), (145, 26), (180, 42), (210, 18), (251, 67), (240, 133), (219, 98), (194, 124), (180, 82), (153, 125), (137, 93)], fill=(*hair, 255))
    mood = emotion.lower()
    if any(k in mood for k in ("fear", "shock", "surpris", "afraid", "scared", "भय", "घाबर")):
        d.ellipse((146, 139, 168, 171), fill=(24, 32, 48, 255))
        d.ellipse((194, 139, 216, 171), fill=(24, 32, 48, 255))
        d.ellipse((166, 184, 198, 222), fill=(75, 36, 44, 255))
    elif any(k in mood for k in ("sad", "cry", "दुःख", "रड")):
        d.line((143, 142, 164, 149), fill=(48, 38, 37, 255), width=5)
        d.line((194, 149, 216, 142), fill=(48, 38, 37, 255), width=5)
        d.ellipse((149, 151, 166, 165), fill=(29, 37, 49, 255))
        d.ellipse((195, 151, 212, 165), fill=(29, 37, 49, 255))
        d.arc((164, 184, 198, 218), 205, 335, fill=(106, 51, 57, 255), width=4)
        d.ellipse((207, 164, 213, 184), fill=(120, 190, 220, 180))
    else:
        d.line((143, 143, 165, 139), fill=(48, 38, 37, 255), width=4)
        d.line((194, 139, 216, 143), fill=(48, 38, 37, 255), width=4)
        d.ellipse((147, 148, 165, 165), fill=(25, 34, 48, 255))
        d.ellipse((195, 148, 213, 165), fill=(25, 34, 48, 255))
        d.arc((164, 177, 198, 205), 10, 165, fill=(106, 51, 57, 255), width=4)
    d.line((105, 322, 139, 350, 121, 379), fill=(100, 129, 157, 255), width=5)
    d.line((259, 322, 225, 350, 244, 379), fill=(100, 129, 157, 255), width=5)
    im.save(path)


def build_image_less_project(project: dict[str, Any], output_dir: str | Path) -> dict[str, Any]:
    """Create deterministic artwork assets for a scene plan without calling image APIs."""
    if not isinstance(project, dict) or not isinstance(project.get("scenes"), list) or not project["scenes"]:
        raise ValueError("Image-less mode requires a non-empty structured scenes list.")
    root = Path(output_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    result = dict(project)
    characters = project.get("characters") or {}
    if not isinstance(characters, dict):
        raise ValueError("characters must be an object keyed by stable character ID.")
    compiled_scenes = []
    for index, source in enumerate(project["scenes"], 1):
        if not isinstance(source, dict):
            raise ValueError(f"scene {index} must be an object.")
        scene = dict(source)
        scene_id = str(scene.get("id") or f"scene_{index:03d}")
        description = " ".join(str(scene.get(key, "")) for key in ("visual_description", "action", "background_description"))
        background_name = f"image_less/{scene_id}_background.png"
        _background(description, root / background_name, scene_id)
        scene["background"] = background_name
        environment = derive_environment(description, float(scene.get("duration") or scene.get("duration_seconds") or 6))
        scene["environment"] = environment
        scene["weather_effects"] = weather_effects(environment)
        apply_environment_to_background(root / background_name, environment)
        scene["color_design"] = resolve_character_palette("", description)
        character_ids = scene.get("character_ids") or list(characters.keys())[:1]
        sprites = []
        for character_index, character_id in enumerate(character_ids):
            if character_id not in characters:
                raise ValueError(f"{scene_id} references unknown character {character_id}.")
            definition = characters[character_id]
            if isinstance(definition, dict):
                char_description = str(definition.get("description") or definition.get("visual_description") or "")
            else:
                char_description = str(definition)
                definition = {"description": char_description}
            if not definition.get("color_palette"):
                definition["color_palette"] = resolve_character_palette(char_description, description)
            if not definition.get("rig"):
                definition["rig"] = build_anatomical_rig(
                    root, str(character_id), char_description,
                    palette=definition["color_palette"]
                )
            characters[character_id] = definition
            x = 270 + (character_index - (len(character_ids) - 1) / 2) * 180
            duration = float(scene.get("duration") or scene.get("duration_seconds") or 6)
            action = str(scene.get("action", "")).lower()
            emotion = str(scene.get("emotion") or "neutral")
            is_locomotion = any(word in action for word in ("walk", "run", "sprint", "चल", "धाव"))
            keyframes = (biomechanical_walk_keyframes(x, 700, duration, action)
                         if is_locomotion else
                         [{"time": 0, "x": x, "y": 700, "scale": 1.0},
                          {"time": duration, "x": x, "y": 700, "scale": 1.0}])
            sprite = {
                "id": str(character_id), "character_id": str(character_id),
                "x": x, "y": 700, "scale": 1.0, "keyframes": keyframes,
                "part_motion": physiology_part_motion(duration, action, emotion,
                                                       int(project.get("fps") or 12)),
                "motion_model": "anatomical_physiology_gait" if is_locomotion else "anatomical_physiology_idle",
            }
            if any(word in description.lower() for word in ("phone", "texting", "text message", "typing", "मेसेज", "फोन")):
                # Cool light from the phone softly reaches the face and hands.
                sprite["character_lights"] = [
                    {"position": [max(0.02, min(0.98, x / 540)), 0.43],
                     "color": [115, 174, 238], "radius": 0.13, "intensity": 0.28},
                    {"position": [max(0.02, min(0.98, x / 540)), 0.58],
                     "color": [104, 163, 226], "radius": 0.10, "intensity": 0.20},
                ]
            sprites.append(sprite)
        vehicle_kind = detect_vehicle_type(description)
        if vehicle_kind:
            vehicle_id = f"vehicle_{scene_id}"
            vehicle_key = f"__{vehicle_id}"
            if vehicle_key not in characters:
                characters[vehicle_key] = {
                    "description": f"procedural {vehicle_kind}",
                    "vehicle_type": vehicle_kind,
                    "vehicle_specs": dict(VEHICLE_SPECS[vehicle_kind]),
                    "rig": build_vehicle_rig(root, vehicle_id, vehicle_kind),
                }
            vehicle_speed = float(scene.get("vehicle_speed_mps") or VEHICLE_SPECS[vehicle_kind]["speed_mps"])
            sprites.append({
                "id": vehicle_id, "character_id": vehicle_key,
                "x": 540, "y": 1530 if vehicle_kind == "motorcycle" else 1550,
                "scale": 1.55 if vehicle_kind == "motorcycle" else 0.82,
                "keyframes": [
                    {"time": 0, "x": 500, "y": 1530 if vehicle_kind == "motorcycle" else 1550, "scale": 1.55 if vehicle_kind == "motorcycle" else 0.82},
                    {"time": float(scene.get("duration") or scene.get("duration_seconds") or 6), "x": 580, "y": 1530 if vehicle_kind == "motorcycle" else 1550, "scale": 1.55 if vehicle_kind == "motorcycle" else 0.82},
                ],
                "part_motion": vehicle_part_motion(vehicle_kind, vehicle_speed,
                    float(scene.get("duration") or scene.get("duration_seconds") or 6),
                    int(project.get("fps") or 12), environment["ground_wetness"]),
                "motion_model": "automotive_wheel_kinematics",
            })
            scene["vehicle_dynamics"] = {
                "vehicle_type": vehicle_kind, "speed_mps": vehicle_speed,
                "wet_tire_spray_factor": min(1.0, environment["ground_wetness"] * vehicle_speed / 18.0),
                "tire_grip_factor": round(1.0 - 0.38 * environment["ground_wetness"], 3),
            }
            if vehicle_kind == "motorcycle":
                steering = float(scene.get("steering_degrees") or 0.0)
                radius = float(scene.get("turn_radius_m") or 1000000.0)
                if abs(steering) > 0.01 and "turn_radius_m" not in scene:
                    radius = VEHICLE_SPECS["motorcycle"]["wheelbase_m"] / abs(math.tan(math.radians(steering)))
                scene["vehicle_dynamics"].update(
                    motorcycle_cornering_dynamics(
                        vehicle_speed, radius, environment["ground_wetness"],
                        float(scene.get("road_bank_degrees") or 0.0),
                    )
                )
            spray_intensity = min(1.0, environment["ground_wetness"] * vehicle_speed / 18.0)
            if spray_intensity > 0:
                scene.setdefault("effects", {})["tire_spray"] = {
                    "intensity": round(spray_intensity, 3),
                    "count": 42,
                    "seed": index * 47,
                    "wheels": [
                        {"x_ratio": 0.345, "y_ratio": 0.797},
                        {"x_ratio": 0.642, "y_ratio": 0.797},
                    ],
                }
        scene["duration"] = float(scene.get("duration") or scene.get("duration_seconds") or 6)
        scene["sprites"] = sprites
        scene.setdefault("camera", {"zoom": 1.0, "keyframes": [{"time": 0, "zoom": 1.0}, {"time": scene["duration"], "zoom": 1.05}]})
        weather = scene["weather_effects"]
        effects = scene.setdefault("effects", {})
        if environment["rain_intensity"] > 0:
            effects.setdefault("rain", {
                "count": round(180 * environment["rain_intensity"]),
                "speed": round(260 + 180 * environment["wind_speed_factor"]),
                "wind_angle_degrees": round(22 * environment["wind_speed_factor"]),
                "seed": index * 31,
            })
        if environment["snow_intensity"] > 0:
            effects.setdefault("snow", {
                "count": round(130 * environment["snow_intensity"]),
                "speed": 48 + round(24 * environment["snow_intensity"]),
                "drift": environment["wind_speed_factor"],
                "seed": index * 41,
            })
        if environment["lightning"]:
            effects.setdefault("lightning", {"enabled": True, "period": 5.2})
        compiled_scenes.append(scene)
    result["characters"] = characters
    result["scenes"] = compiled_scenes
    result["image_less_generated"] = True
    result["image_generation_provider"] = "none"
    return result
