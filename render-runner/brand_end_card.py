"""Aspect-aware UNTRACED brand end card and subscribe CTA for rendered videos."""
from __future__ import annotations

import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

SIZES = {"9:16": (720, 1280), "16:9": (1280, 720), "4:5": (864, 1080)}


def create_brand_end_card(path: Path, aspect: str) -> Path:
    """Create a clean, reusable UNTRACED outro card for the requested aspect."""
    if aspect not in SIZES:
        raise ValueError("Unsupported UNTRACED end-card aspect: " + str(aspect))
    width, height = SIZES[aspect]
    image = Image.new("RGB", (width, height))
    pixels = image.load()
    # Subtle charcoal-to-midnight gradient; keep the center calm for legibility.
    for y in range(height):
        t = y / max(1, height - 1)
        shade = int(13 + 9 * t)
        for x in range(width):
            glow = max(0.0, 1.0 - (((x - width * 0.5) / (width * 0.8)) ** 2 +
                                   ((y - height * 0.43) / (height * 0.75)) ** 2))
            lift = int(9 * glow)
            pixels[x, y] = (shade + lift, shade + lift, shade + lift + 3)
    draw = ImageDraw.Draw(image)
    scale = min(width / 720, height / 1280)
    def font(size: int, bold: bool = False):
        candidates = [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
        ]
        for candidate in candidates:
            try:
                return ImageFont.truetype(candidate, max(12, round(size * scale)))
            except OSError:
                pass
        return ImageFont.load_default()

    center_x = width // 2
    center_y = height // 2
    brand_font = font(76, True)
    tagline_font = font(19, False)
    cta_font = font(24, True)
    small_font = font(15, False)
    brand = "UNTRACED"
    bounds = draw.textbbox((0, 0), brand, font=brand_font, stroke_width=0)
    brand_y = center_y - round(100 * scale)
    draw.text((center_x - (bounds[2] - bounds[0]) // 2, brand_y), brand,
              font=brand_font, fill=(239, 215, 170), stroke_width=0)
    byline = "BY PRATIK"
    byline_font = font(17, True)
    byline_box = draw.textbbox((0, 0), byline, font=byline_font)
    byline_y = brand_y + round(78 * scale)
    draw.text((center_x - (byline_box[2] - byline_box[0]) // 2, byline_y),
              byline, font=byline_font, fill=(190, 190, 194))
    line_y = brand_y + round(125 * scale)
    line_width = round(150 * scale)
    draw.rounded_rectangle((center_x - line_width // 2, line_y,
                            center_x + line_width // 2, line_y + max(2, round(3 * scale))),
                           radius=max(1, round(2 * scale)), fill=(177, 137, 79))
    tagline = "STORIES THAT STAY WITH YOU"
    box = draw.textbbox((0, 0), tagline, font=tagline_font)
    tagline_y = line_y + round(35 * scale)
    draw.text((center_x - (box[2] - box[0]) // 2, tagline_y), tagline,
              font=tagline_font, fill=(190, 190, 194))
    button_w, button_h = round(290 * scale), round(66 * scale)
    button_top = tagline_y + round(75 * scale)
    draw.rounded_rectangle((center_x - button_w // 2, button_top,
                            center_x + button_w // 2, button_top + button_h),
                           radius=round(16 * scale), fill=(181, 45, 47),
                           outline=(224, 175, 116), width=max(1, round(2 * scale)))
    cta = "SUBSCRIBE"
    box = draw.textbbox((0, 0), cta, font=cta_font)
    draw.text((center_x - (box[2] - box[0]) // 2,
               button_top + (button_h - (box[3] - box[1])) // 2 - box[1]),
              cta, font=cta_font, fill=(255, 250, 242))
    footer = "FOR MORE ANIME STORIES"
    box = draw.textbbox((0, 0), footer, font=small_font)
    footer_y = button_top + button_h + round(28 * scale)
    draw.text((center_x - (box[2] - box[0]) // 2, footer_y),
              footer, font=small_font, fill=(166, 166, 172))
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, format="PNG", optimize=True)
    return path


def append_brand_end_card(source: Path, destination: Path, aspect: str, workdir: Path) -> Path:
    """Append a short branded outro while preserving story audio and adding silence at the end."""
    if aspect not in SIZES:
        raise ValueError("Unsupported UNTRACED end-card aspect: " + str(aspect))
    if not source.is_file() or source.stat().st_size == 0:
        raise ValueError("Rendered source video is missing or empty.")
    width, height = SIZES[aspect]
    card = create_brand_end_card(workdir / ("untraced_end_card_" + aspect.replace(":", "x") + ".png"), aspect)
    outro = workdir / ("untraced_outro_" + aspect.replace(":", "x") + ".mp4")
    subprocess.run([
        "ffmpeg", "-hide_banner", "-y", "-loop", "1", "-i", str(card),
        "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
        "-t", "2.8", "-r", "30", "-vf", f"scale={width}:{height},setsar=1,format=yuv420p",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "24",
        "-c:a", "aac", "-b:a", "128k", "-shortest", str(outro)
    ], check=True, capture_output=True, text=True)
    subprocess.run([
        "ffmpeg", "-hide_banner", "-y", "-i", str(source), "-i", str(outro),
        "-filter_complex",
        f"[0:v]scale={width}:{height},fps=30,format=yuv420p,setsar=1[v0];"
        "[1:v]fps=30,format=yuv420p,setsar=1[v1];"
        "[0:a]aresample=48000[a0];[1:a]aresample=48000[a1];"
        "[v0][a0][v1][a1]concat=n=2:v=1:a=1[v][a]",
        "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "veryfast",
        "-crf", "24", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart",
        str(destination)
    ], check=True, capture_output=True, text=True)
    if not destination.is_file() or destination.stat().st_size == 0:
        raise RuntimeError("UNTRACED branded final video was not created.")
    return destination
