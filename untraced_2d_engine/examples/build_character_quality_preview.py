"""Render a deterministic character-stability, blink and lighting QA preview."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

from untraced_2d_engine.anatomy import build_anatomical_rig, physiology_part_motion
from untraced_2d_engine.engine import encode_video, render_project

WIDTH, HEIGHT = 1080, 1920


def _build_room(root: Path) -> None:
    room = Image.new("RGBA", (WIDTH, HEIGHT))
    pixels = room.load()
    for y in range(HEIGHT):
        t = y / (HEIGHT - 1)
        color = (int(8 + 7*t), int(15 + 12*t), int(34 + 17*t), 255)
        for x in range(WIDTH):
            pixels[x, y] = color
    draw = ImageDraw.Draw(room)
    draw.rectangle((0, 1120, WIDTH, HEIGHT), fill=(10, 14, 27, 255))
    draw.rounded_rectangle((90, 1050, 990, 1510), radius=36,
                           fill=(25, 34, 54, 255), outline=(65, 77, 103, 255), width=8)
    draw.rectangle((120, 240, 560, 1010), fill=(7, 18, 42, 255))
    draw.rectangle((105, 225, 575, 260), fill=(28, 35, 54, 255))
    draw.rectangle((100, 1000, 580, 1030), fill=(40, 48, 67, 255))
    draw.rectangle((900, 620, 930, 1010), fill=(37, 37, 48, 255))
    draw.polygon([(835, 700), (1000, 700), (965, 565), (875, 565)],
                 fill=(199, 157, 113, 255))
    draw.ellipse((860, 545, 975, 600), fill=(255, 222, 170, 255))
    room.save(root / "room.png")

    moon = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    md = ImageDraw.Draw(moon)
    md.ellipse((300, 340, 430, 470), fill=(225, 231, 235, 245))
    md.ellipse((340, 320, 460, 440), fill=(7, 18, 42, 255))
    for index in range(24):
        x = 135 + (index * 67) % 390
        y = 280 + (index * 113) % 700
        md.ellipse((x, y, x+3, y+3), fill=(190, 210, 235, 150))
    for i, (x, width, height) in enumerate([
        (125, 72, 250), (205, 88, 360), (300, 70, 290),
        (380, 90, 410), (480, 58, 230),
    ]):
        top = 1000 - height
        md.rectangle((x, top, x+width, 1000), fill=(8, 15, 31, 255))
        for wy in range(top+25, 990, 48):
            for wx in range(x+12, x+width-8, 22):
                if (wx + wy + i) % 3:
                    md.rectangle((wx, wy, wx+6, wy+12), fill=(125, 170, 206, 125))
    moon.save(root / "moon_city.png")

    window = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    wd = ImageDraw.Draw(window)
    wd.rectangle((105, 220, 580, 1030), outline=(40, 48, 67, 255), width=24)
    wd.line((340, 230, 340, 1020), fill=(43, 53, 72, 255), width=14)
    wd.line((115, 630, 570, 630), fill=(43, 53, 72, 255), width=14)
    wd.polygon([(75, 245), (180, 245), (195, 1030), (85, 1040)], fill=(30, 43, 68, 240))
    wd.polygon([(520, 245), (610, 245), (590, 1040), (500, 1030)], fill=(25, 38, 62, 235))
    window.save(root / "window.png")

    bed = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    bd = ImageDraw.Draw(bed)
    bd.polygon([(0, 1510), (220, 1450), (530, 1480), (790, 1440),
                (WIDTH, 1490), (WIDTH, HEIGHT), (0, HEIGHT)],
               fill=(25, 39, 64, 255))
    bd.line((0, 1530, 250, 1490, 540, 1515, 810, 1475, WIDTH, 1525),
            fill=(92, 111, 145, 180), width=8)
    bed.save(root / "bed.png")


def build(output_dir: str | Path) -> Path:
    root = Path(output_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    _build_room(root)
    rig = build_anatomical_rig(root, "gemini_review_character_v1",
                               "young traveler in a dark jacket", emotion="neutral")
    rig_parts = {part["id"]: part for part in rig}
    if rig_parts["hair"]["y"] != -116 or not rig_parts["head"]["constraints"].get("rigid_head"):
        raise RuntimeError("Generated head/hair rig failed its silhouette-lock acceptance checks")
    if set(rig_parts["eyelids"]["states"]) != {"open", "half", "closed"}:
        raise RuntimeError("Generated eyelid rig is missing an authored blink in-between")
    project = {
        "fps": 24,
        "aspect_ratio": "9:16",
        "characters": {
            "review_character": {
                "display_name": "Review Character",
                "identity_lock": True,
                "rig": rig,
            }
        },
        "scenes": [{
            "id": "gemini_visual_quality_review",
            "duration": 5.0,
            "background": "room.png",
            "background_layers": [
                {"asset": "moon_city.png", "depth": 0.18},
                {"asset": "window.png", "depth": 0.72},
            ],
            "lighting": {"sources": [
                {"position": [0.30, 0.38], "radius": 0.24,
                 "color": [150, 190, 245], "intensity": 0.30},
                {"position": [0.86, 0.37], "radius": 0.22,
                 "color": [255, 184, 112], "intensity": 0.24},
            ]},
            "camera": {"keyframes": [
                {"time": 0, "x": -8, "y": 0, "zoom": 1.0},
                {"time": 5, "x": 8, "y": -5, "zoom": 1.035},
            ]},
            "sprites": [
                {
                    "id": "character",
                    "character_id": "review_character",
                    "x": 540, "y": 1430, "scale": 1.15,
                    "part_motion": physiology_part_motion(5.0, "stand still", "neutral", fps=24),
                    "rim_lights": [
                        {"direction": "left", "color": [150, 190, 245],
                         "intensity": 0.24, "edge_width": 3, "softness": 1.1},
                        {"direction": "right", "color": [255, 184, 112],
                         "intensity": 0.12, "edge_width": 2, "softness": 1.0},
                    ],
                },
                {"id": "bed_foreground", "asset": "bed.png", "x": 540, "y": 960, "scale": 1},
            ],
        }],
    }
    project_path = root / "character_quality_preview.json"
    project_path.write_text(json.dumps(project, indent=2), encoding="utf-8")
    frames = root / "frames"
    render_project(project_path, frames, aspect="9:16", fps=24)
    video = root / "untraced-character-quality-preview.mp4"
    encode_video(frames, video, fps=24)

    selected = [0, 24, 36, 48, 72, 119]
    thumbnails = []
    for frame_index in selected:
        frame = Image.open(frames / f"frame_{frame_index:06d}.png").convert("RGB")
        thumbnails.append(ImageOps.contain(frame, (270, 480)))
    contact = Image.new("RGB", (810, 960), (12, 16, 28))
    for index, thumbnail in enumerate(thumbnails):
        x = (index % 3) * 270
        y = (index // 3) * 480
        contact.paste(thumbnail, (x, y))
    contact.save(root / "character-quality-contact-sheet.png")
    print(f"Rendered character QA preview: {video}")
    return video


if __name__ == "__main__":
    destination = sys.argv[1] if len(sys.argv) > 1 else "/tmp/untraced-character-quality"
    build(destination)
