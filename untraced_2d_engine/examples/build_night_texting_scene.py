"""Build a zero-cost 48-second cinematic night-romance anime scene.

Run from the repository root:
    python -m untraced_2d_engine.examples.build_night_texting_scene

Optional local audio:
    python -m untraced_2d_engine.examples.build_night_texting_scene \
        --narration narration.wav --music piano.mp3 --ambience rain.mp3

The builder uses the project's existing anatomical rig, part-state timelines,
lighting, rain, camera and FFmpeg encoder. It does not call a hosted AI API.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from untraced_2d_engine.engine import encode_video, render_project
from untraced_2d_engine.procedural_art import build_image_less_project

WIDTH, HEIGHT = 1080, 1920
FPS = 24
TOTAL_SECONDS = 48.0
EXAMPLE_DIR = ROOT / "untraced_2d_engine" / "examples"


def _vertical_gradient() -> Image.Image:
    image = Image.new("RGBA", (WIDTH, HEIGHT))
    draw = ImageDraw.Draw(image)
    for y in range(HEIGHT):
        t = y / (HEIGHT - 1)
        draw.line((0, y, WIDTH, y),
                  fill=(int(7 + 17*t), int(12 + 20*t), int(25 + 31*t), 255))
    return image


def _room_background(path: Path, root: Path, variant: str = "ayan") -> str:
    """Create a deterministic, layered night room plate with window/rain/lamp."""
    path.parent.mkdir(parents=True, exist_ok=True)
    image = _vertical_gradient()
    draw = ImageDraw.Draw(image, "RGBA")
    if variant == "naziya":
        window = (360, 150, 1000, 850)
        lamp_x = 130
        floor_y = 1370
        room_tint = (19, 27, 43, 255)
    else:
        window = (70, 160, 690, 900)
        lamp_x = 850
        floor_y = 1370
        room_tint = (14, 22, 39, 255)

    # Wall and window recess.
    draw.rectangle((0, 0, WIDTH, floor_y), fill=room_tint)
    draw.rounded_rectangle((window[0]-18, window[1]-18, window[2]+18, window[3]+18),
                           radius=22, fill=(30, 42, 60, 255),
                           outline=(93, 119, 151, 220), width=6)
    draw.rectangle(window, fill=(8, 19, 39, 255))

    # Moon, blurred halo and distant city lights.
    moon = Image.new("RGBA", image.size, (0, 0, 0, 0))
    md = ImageDraw.Draw(moon)
    mx = window[0] + int((window[2]-window[0]) * 0.66)
    my = window[1] + 150
    md.ellipse((mx-92, my-92, mx+92, my+92), fill=(125, 180, 235, 65))
    image = Image.alpha_composite(image, moon.filter(ImageFilter.GaussianBlur(55)))
    draw = ImageDraw.Draw(image, "RGBA")
    draw.ellipse((mx-34, my-34, mx+34, my+34), fill=(230, 240, 255, 240))
    for i in range(34):
        x = window[0] + 25 + ((i * 83 + 29) % max(1, window[2]-window[0]-50))
        y = window[1] + 210 + ((i * 47 + 11) % max(1, window[3]-window[1]-230))
        color = (255, 190, 125, 55) if i % 3 == 0 else (135, 185, 245, 48)
        draw.ellipse((x-7, y-7, x+7, y+7), fill=color)

    # Window mullions and rain trails, deterministic rather than per-frame noise.
    mid_x = (window[0] + window[2]) // 2
    mid_y = (window[1] + window[3]) // 2
    draw.line((mid_x, window[1], mid_x, window[3]), fill=(35, 49, 69, 255), width=10)
    draw.line((window[0], mid_y, window[2], mid_y), fill=(35, 49, 69, 255), width=10)
    for i in range(105):
        x = window[0] + 12 + ((i * 67 + 13) % (window[2]-window[0]-24))
        y = window[1] + 12 + ((i * 97 + 23) % (window[3]-window[1]-55))
        length = 16 + (i * 13) % 38
        draw.line((x, y, x-4, y+length),
                  fill=(180, 213, 241, 45 + (i % 5)*12), width=2)

    # Practical lamp with a soft warm pool.
    glow = Image.new("RGBA", image.size, (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((lamp_x-190, 620, lamp_x+190, 1120), fill=(255, 176, 105, 76))
    image = Image.alpha_composite(image, glow.filter(ImageFilter.GaussianBlur(78)))
    draw = ImageDraw.Draw(image, "RGBA")
    draw.polygon([(lamp_x-72, 900), (lamp_x+72, 900),
                  (lamp_x+105, 810), (lamp_x-105, 810)],
                 fill=(236, 190, 139, 230))
    draw.rectangle((lamp_x-9, 900, lamp_x+9, 1100), fill=(43, 43, 51, 255))
    draw.ellipse((lamp_x-90, 1090, lamp_x+90, 1120), fill=(28, 32, 42, 255))
    draw.rectangle((0, floor_y, WIDTH, HEIGHT), fill=(10, 15, 26, 255))
    draw.line((0, floor_y, WIDTH, floor_y), fill=(78, 94, 117, 130), width=4)
    image.convert("RGB").save(path, quality=94)
    return path.relative_to(root).as_posix()


def _split_background(path: Path, asset_dir: Path, root: Path) -> str:
    """Compose two independent room plates into top/bottom portrait panels."""
    path.parent.mkdir(parents=True, exist_ok=True)
    top = Image.open(asset_dir / "ayan_room.png").convert("RGBA").resize((1000, 870))
    bottom = Image.open(asset_dir / "naziya_room.png").convert("RGBA").resize((1000, 870))
    canvas = Image.new("RGBA", (WIDTH, HEIGHT), (5, 8, 16, 255))
    mask = Image.new("L", top.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, 999, 869), radius=28, fill=255)
    canvas.paste(top, (40, 45), mask)
    canvas.paste(bottom, (40, 1005), mask)
    draw = ImageDraw.Draw(canvas, "RGBA")
    draw.rectangle((0, 940, WIDTH, 980), fill=(5, 8, 16, 255))
    draw.line((80, 959, WIDTH-80, 959), fill=(116, 143, 178, 185), width=3)
    canvas.convert("RGB").save(path, quality=94)
    return path.relative_to(root).as_posix()


def _phone_asset(path: Path, root: Path) -> str:
    """Draw a small glowing phone prop so texting is visible, not only implied."""
    path.parent.mkdir(parents=True, exist_ok=True)
    phone = Image.new("RGBA", (120, 220), (0, 0, 0, 0))
    d = ImageDraw.Draw(phone, "RGBA")
    d.rounded_rectangle((8, 4, 112, 216), radius=18,
                        fill=(8, 12, 20, 255), outline=(112, 137, 165, 255), width=4)
    d.rounded_rectangle((16, 22, 104, 198), radius=10,
                        fill=(24, 47, 72, 255), outline=(100, 155, 205, 180), width=2)
    d.rounded_rectangle((43, 10, 77, 15), radius=3, fill=(95, 112, 132, 255))
    # Two small chat bubbles make the prop legible at portrait-video scale.
    d.rounded_rectangle((24, 54, 82, 82), radius=9, fill=(63, 118, 160, 255))
    d.rounded_rectangle((40, 94, 96, 124), radius=9, fill=(216, 226, 236, 255))
    d.rounded_rectangle((24, 136, 78, 164), radius=9, fill=(63, 118, 160, 255))
    d.ellipse((54, 204, 66, 216), fill=(110, 130, 150, 255))
    phone.save(path)
    return path.relative_to(root).as_posix()


def _add_phone_prop(scene: dict[str, Any], character_id: str,
                    x: float, y: float, asset: str) -> None:
    """Place the phone beside the character's near hand as a foreground prop."""
    offset = 92 if character_id == "ayan" else -92
    scene["sprites"].append({
        "id": f"{character_id}_phone",
        "asset": asset,
        "x": x + offset,
        "y": y - 220,
        "scale": 0.78,
        "rotation": -7 if character_id == "ayan" else 7,
        "opacity": 0.98,
    })


def _add_face_state_assets(project: dict[str, Any], root: Path) -> None:
    """Attach real brows/mouth image states to the existing anatomical rig."""
    for character_id, definition in project["characters"].items():
        rig = definition["rig"]
        folder = root / "image_less" / ("face_states_" + character_id)
        folder.mkdir(parents=True, exist_ok=True)
        for part in rig:
            part_id = part["id"]
            if part_id not in ("brows", "mouth"):
                continue
            size = (110, 24) if part_id == "brows" else (34, 24)
            states: dict[str, str] = {}
            variants = ("neutral", "smile", "worried", "shocked", "sad")
            for state in variants:
                layer = Image.new("RGBA", size, (0, 0, 0, 0))
                d = ImageDraw.Draw(layer)
                if part_id == "brows":
                    color = (45, 32, 34, 255)
                    if state == "shocked":
                        d.line((8, 8, 46, 2), fill=color, width=5)
                        d.line((64, 2, 102, 8), fill=color, width=5)
                    elif state == "worried":
                        d.line((8, 5, 46, 12), fill=color, width=5)
                        d.line((64, 12, 102, 5), fill=color, width=5)
                    elif state == "sad":
                        d.arc((7, 1, 49, 24), 195, 345, fill=color, width=4)
                        d.arc((61, 1, 103, 24), 195, 345, fill=color, width=4)
                    else:
                        d.arc((7, 4, 47, 21), 195, 345, fill=color, width=4)
                        d.arc((63, 4, 103, 21), 195, 345, fill=color, width=4)
                else:
                    color = (105, 43, 52, 255)
                    if state == "smile":
                        d.arc((3, 0, 31, 22), 5, 175, fill=color, width=3)
                    elif state == "shocked":
                        d.ellipse((11, 3, 23, 20), outline=color, width=3)
                    elif state == "worried":
                        d.arc((3, 7, 31, 25), 185, 350, fill=color, width=3)
                    elif state == "sad":
                        d.arc((3, 8, 31, 25), 185, 350, fill=color, width=3)
                    else:
                        d.line((9, 12, 25, 12), fill=color, width=3)
                name = f"{part_id}_{state}.png"
                asset_path = folder / name
                layer.save(asset_path)
                states[state] = asset_path.relative_to(root).as_posix()
            part["states"] = states


def _face_timeline(duration: float, expression: str) -> dict[str, list[dict[str, Any]]]:
    states = {
        "neutral": "neutral", "smile": "smile", "worried": "worried",
        "shocked": "shocked", "sad": "sad",
    }
    return {
        "brows": [{"time": 0.0, "state": states[expression]}],
        "mouth": [{"time": 0.0, "state": states[expression]}],
        "eyelids": [
            {"time": 0.0, "state": "open"},
            {"time": min(2.5, duration * 0.34), "state": "half"},
            {"time": min(2.58, duration * 0.36), "state": "closed"},
            {"time": min(2.66, duration * 0.38), "state": "open"},
        ],
    }


def _sprite(scene: dict[str, Any], character_id: str, x: float, y: float,
            expression: str = "neutral", scale: float = 1.0) -> dict[str, Any]:
    duration = float(scene["duration"])
    sprite = next(s for s in scene["sprites"] if s["character_id"] == character_id)
    sprite.update({
        "x": x, "y": y, "scale": scale,
        "keyframes": [
            {"time": 0.0, "x": x-8, "y": y, "scale": scale},
            {"time": duration*0.5, "x": x+8, "y": y-5, "scale": scale*1.01},
            {"time": duration, "x": x, "y": y, "scale": scale},
        ],
        "easing": "smoothstep",
        "part_states": _face_timeline(duration, expression),
        "character_lights": [{
            "position": [max(0.02, min(0.98, x / WIDTH)), max(0.02, min(0.98, (y - 430) / HEIGHT))],
            "color": [174, 215, 255], "radius": 0.18, "intensity": 0.38,
        }],
        "rim_lights": [{
            "direction": "left" if character_id == "ayan" else "right",
            "color": [118, 166, 220], "intensity": 0.18,
            "edge_width": 3, "softness": 1.5,
        }],
    })
    # Restrained secondary head motion; part_motion keys are local rig transforms.
    sprite["part_motion"] = {
        "head": {"keyframes": [
            {"time": 0.0, "rotation": -2 if character_id == "ayan" else 2},
            {"time": duration*0.45, "rotation": -6 if character_id == "ayan" else 6},
            {"time": duration, "rotation": 0},
        ]},
        "torso": {"keyframes": [
            {"time": 0.0, "rotation": 0},
            {"time": duration*0.5, "rotation": -1.5 if character_id == "ayan" else 1.5},
            {"time": duration, "rotation": 0},
        ]},
    }
    return sprite


def build_night_project(root: Path = ROOT) -> Path:
    root = Path(root).resolve()
    project_root = root / "untraced_2d_engine" / "examples"
    project_root.mkdir(parents=True, exist_ok=True)
    asset_dir = project_root / "assets" / "night_romance_48s"
    asset_dir.mkdir(parents=True, exist_ok=True)
    # All scene assets are relative to the JSON project directory, as required by render_project.
    ayan_bg = _room_background(asset_dir / "ayan_room.png", project_root, "ayan")
    naziya_bg = _room_background(asset_dir / "naziya_room.png", project_root, "naziya")
    split_bg = _split_background(asset_dir / "split_screen.png", asset_dir, project_root)
    phone_asset = _phone_asset(asset_dir / "phone.png", project_root)

    beats = [
        ("ayan_first_message", 8.0, ["ayan"], "Ayan reads a message in the rainy night room", "neutral"),
        ("naziya_reply", 8.0, ["naziya"], "Naziya reads the message and begins to smile", "smile"),
        ("mysterious_message", 8.0, ["ayan"], "A sudden message changes Ayan's expression", "shocked"),
        ("silent_truth", 10.0, ["naziya"], "Naziya pauses, worried by what she has read", "worried"),
        ("two_rooms_one_moment", 8.0, ["ayan", "naziya"], "Two separate rooms, one shared unanswered question", "neutral"),
        ("unfinished_ending", 6.0, ["ayan", "naziya"], "Both characters quietly look at their phones as rain continues", "sad"),
    ]
    source = {
        "title": "UNTRACED — Night Rain: An Unsent Message",
        "fps": FPS,
        "aspect_ratio": "9:16",
        "characters": {
            "ayan": {"display_name": "Ayan", "identity_lock": True,
                     "description": "young Indian anime man, warm medium skin, dark side-swept hair, navy casual jacket over ivory shirt"},
            "naziya": {"display_name": "Naziya", "identity_lock": True,
                       "description": "young Indian anime woman, warm medium skin, long dark hair, teal kurti and rose scarf"},
        },
        "scenes": [{
            "id": scene_id, "duration": duration,
            "visual_description": description,
            "background_description": "cinematic rainy night room, moonlit window and warm bedside lamp",
            "action": "quietly standing and reading a phone message",
            "emotion": expression,
            "character_ids": character_ids,
        } for scene_id, duration, character_ids, description, expression in beats],
    }
    project = build_image_less_project(source, project_root)
    _add_face_state_assets(project, project_root)

    for index, scene in enumerate(project["scenes"]):
        scene["effects"] = {"rain": {
            "count": 115 if index != 4 else 90, "speed": 265,
            "opacity": 64, "length": 23, "wind_angle_degrees": -5, "seed": 2026 + index,
        }}
        scene["lighting"] = {"sources": [
            {"position": [0.34, 0.27], "color": [150, 190, 240], "radius": 0.34, "intensity": 0.22},
            {"position": [0.82, 0.53], "color": [255, 182, 112], "radius": 0.32, "intensity": 0.20},
        ]}
        scene["color_design"] = {"ambient_rgb": [0.84, 0.90, 1.0]}
        scene["camera"] = {"zoom": 1.0, "keyframes": [
            {"time": 0.0, "x": 0, "y": 0, "zoom": 1.0},
            {"time": scene["duration"]*0.55, "x": 0, "y": -24, "zoom": 1.08 if index in (2, 5) else 1.04},
            {"time": scene["duration"], "x": 0, "y": 0, "zoom": 1.0},
        ]}
        if index == 0:
            scene["background"] = ayan_bg
            _sprite(scene, "ayan", 540, 1300, "neutral", 1.05)
            _add_phone_prop(scene, "ayan", 540, 1300, phone_asset)
        elif index == 1:
            scene["background"] = naziya_bg
            _sprite(scene, "naziya", 540, 1300, "smile", 1.05)
            _add_phone_prop(scene, "naziya", 540, 1300, phone_asset)
        elif index == 2:
            scene["background"] = ayan_bg
            _sprite(scene, "ayan", 540, 1300, "shocked", 1.12)
            _add_phone_prop(scene, "ayan", 540, 1300, phone_asset)
        elif index == 3:
            scene["background"] = naziya_bg
            _sprite(scene, "naziya", 540, 1300, "worried", 1.06)
            _add_phone_prop(scene, "naziya", 540, 1300, phone_asset)
        else:
            scene["background"] = split_bg
            # Split-screen composition is authored into the background plate.
            # Keep the camera locked so neither panel is cropped.
            scene["camera"] = {"zoom": 1.0, "keyframes": [
                {"time": 0.0, "x": 0, "y": 0, "zoom": 1.0},
                {"time": scene["duration"], "x": 0, "y": 0, "zoom": 1.0},
            ]}
            _sprite(scene, "ayan", 520, 770 if index == 4 else 770, "neutral" if index == 4 else "sad", 0.92)
            _sprite(scene, "naziya", 560, 1640, "neutral" if index == 4 else "sad", 0.92)
            _add_phone_prop(scene, "ayan", 520, 770, phone_asset)
            _add_phone_prop(scene, "naziya", 560, 1640, phone_asset)

    project["title"] = source["title"]
    project["fps"] = FPS
    project["aspect_ratio"] = "9:16"
    out = project_root / "night_romance_48s.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(project, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--narration", type=Path)
    parser.add_argument("--music", type=Path)
    parser.add_argument("--ambience", type=Path)
    parser.add_argument("--no-encode", action="store_true")
    parser.add_argument("--fps", type=int, default=FPS, help="Render FPS (default: 24)")
    args = parser.parse_args()

    project_path = build_night_project()
    frames_dir = ROOT / "out" / "night_romance_48s_frames"
    video_path = ROOT / "out" / "night_romance_48s.mp4"
    info = render_project(project_path, frames_dir, aspect="9:16", fps=args.fps)
    print("Render:", json.dumps(info, indent=2))
    if not args.no_encode:
        for audio in (args.narration, args.music, args.ambience):
            if audio is not None and not audio.is_file():
                raise FileNotFoundError(f"Audio file not found: {audio}")
        result = encode_video(
            frames_dir, video_path, fps=args.fps,
            narration=args.narration, background_music=args.music,
            ambience=args.ambience,
        )
        print("Encoded:", result)


if __name__ == "__main__":
    main()
