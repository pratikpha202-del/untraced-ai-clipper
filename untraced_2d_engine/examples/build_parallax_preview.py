"""Build a deterministic multi-plane parallax MP4 using local Pillow assets only."""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw

from untraced_2d_engine.engine import encode_video, render_project


WIDTH, HEIGHT = 1080, 1920


def _sky(path: Path) -> None:
    image = Image.new("RGBA", (WIDTH, HEIGHT))
    pixels = image.load()
    for y in range(HEIGHT):
        amount = y / (HEIGHT - 1)
        color = (
            round(13 + 18 * amount),
            round(25 + 30 * amount),
            round(54 + 45 * amount),
            255,
        )
        for x in range(WIDTH):
            pixels[x, y] = color
    draw = ImageDraw.Draw(image)
    for x, y, radius in [(120, 210, 4), (310, 380, 3), (790, 250, 4),
                         (920, 510, 3), (610, 150, 3), (470, 520, 2)]:
        draw.ellipse((x-radius, y-radius, x+radius, y+radius), fill=(225, 235, 255, 210))
    image.save(path)


def _mountains(path: Path) -> None:
    image = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.polygon([(0, 1050), (170, 720), (360, 1010), (570, 650),
                  (820, 1030), (990, 760), (1080, 930), (1080, 1920), (0, 1920)],
                 fill=(57, 82, 121, 255))
    draw.polygon([(570, 650), (510, 745), (570, 720), (625, 770)],
                 fill=(188, 204, 224, 220))
    draw.polygon([(990, 760), (940, 850), (990, 820), (1035, 875)],
                 fill=(188, 204, 224, 200))
    draw.ellipse((108, 588, 132, 612), fill=(0, 255, 255, 255))
    image.save(path)


def _city(path: Path) -> None:
    image = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    buildings = [(35, 1040, 190, 1510), (220, 930, 380, 1510),
                 (415, 1110, 560, 1510), (610, 890, 800, 1510),
                 (845, 1020, 1040, 1510)]
    for index, (left, top, right, bottom) in enumerate(buildings):
        draw.rectangle((left, top, right, bottom), fill=(27, 43, 68, 245))
        for wx in range(left + 22, right - 12, 38):
            for wy in range(top + 32, bottom - 25, 54):
                if (wx // 38 + wy // 54 + index) % 3:
                    draw.rectangle((wx, wy, wx + 12, wy + 20), fill=(222, 190, 118, 190))
    draw.rectangle((480, 1380, 520, 1420), fill=(255, 255, 0, 255))
    image.save(path)


def _foreground(path: Path) -> None:
    image = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    # Tree silhouettes and a low railing form a clear near-depth reference.
    for x, height in [(55, 450), (270, 360), (900, 500), (1030, 390)]:
        base = 1660
        draw.rectangle((x - 15, base - height // 2, x + 15, base), fill=(10, 24, 31, 255))
        draw.ellipse((x - height // 2, base - height, x + height // 2, base + 35),
                     fill=(13, 38, 42, 245))
    draw.rectangle((0, 1685, WIDTH, 1735), fill=(8, 20, 27, 255))
    for x in range(40, WIDTH, 150):
        draw.rectangle((x, 1640, x + 14, 1840), fill=(8, 20, 27, 255))
    draw.ellipse((882, 1792, 918, 1828), fill=(255, 0, 255, 255))
    image.save(path)


def build(output_dir: str | Path) -> Path:
    output = Path(output_dir).resolve()
    output.mkdir(parents=True, exist_ok=True)
    _sky(output / "sky.png")
    _mountains(output / "mountains.png")
    _city(output / "city.png")
    _foreground(output / "foreground.png")

    project = {
        "fps": 24,
        "aspect_ratio": "9:16",
        "scenes": [{
            "duration": 4,
            "background_layers": [
                {"asset": "sky.png", "depth": 0.05},
                {"asset": "mountains.png", "depth": 0.25},
                {"asset": "city.png", "depth": 0.60},
                {"asset": "foreground.png", "depth": 0.95},
            ],
            "camera": {
                "keyframes": [
                    {"time": 0, "x": -60, "y": 0, "zoom": 1.1},
                    {"time": 4, "x": 60, "y": 0, "zoom": 1.1},
                ]
            },
        }],
    }
    import json
    project_path = output / "parallax_scene.json"
    project_path.write_text(json.dumps(project, indent=2), encoding="utf-8")
    frames = output / "frames"
    render_project(project_path, frames, aspect="9:16", fps=24)

    def marker_centroid_x(frame_path: Path, marker: str) -> float:
        frame = Image.open(frame_path).convert("RGBA")
        pixels = frame.load()
        coordinates = []
        for y in range(frame.height):
            for x in range(frame.width):
                red, green, blue, alpha = pixels[x, y]
                if alpha == 0:
                    continue
                matched = (
                    (marker == "far" and red < 50 and green > 220 and blue > 220)
                    or (marker == "mid" and red > 220 and green > 220 and blue < 50)
                    or (marker == "near" and red > 220 and green < 50 and blue > 220)
                )
                if matched:
                    coordinates.append(x)
        if not coordinates:
            raise RuntimeError(f"Missing {marker}-plane QA marker in {frame_path.name}")
        return sum(coordinates) / len(coordinates)

    first_frame = frames / "frame_000000.png"
    last_frame = frames / "frame_000095.png"
    for marker, depth in (("far", 0.25), ("mid", 0.60), ("near", 0.95)):
        displacement = marker_centroid_x(last_frame, marker) - marker_centroid_x(first_frame, marker)
        expected = -120 * depth
        if abs(displacement - expected) > 4:
            raise RuntimeError(
                f"{marker}-plane parallax mismatch: expected {expected:.1f}px, got {displacement:.1f}px"
            )
        print(f"{marker}-plane displacement: {displacement:.1f}px (expected {expected:.1f}px)")

    video = output / "untraced-multi-plane-parallax.mp4"
    encode_video(frames, video, fps=24)
    return video


if __name__ == "__main__":
    destination = sys.argv[1] if len(sys.argv) > 1 else "/tmp/untraced-parallax"
    result = build(destination)
    print(f"Rendered and encoded: {result}")
