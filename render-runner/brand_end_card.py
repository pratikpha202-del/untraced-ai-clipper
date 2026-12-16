"""Premium aspect-aware UNTRACED brand end card for rendered videos."""
from __future__ import annotations

import math
import random
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageFilter

from untraced_2d_engine.engine import _ffmpeg_subprocess_env

SIZES = {"9:16": (1080, 1920), "16:9": (1920, 1080), "4:5": (1080, 1350)}
GOLD_TOP = (255, 239, 190)
GOLD_MID = (218, 174, 91)
GOLD_LOW = (132, 88, 34)


def _font(size: int, family: str = "display") -> ImageFont.FreeTypeFont:
    """Prefer distinctive serif display lettering; fall back safely in CI."""
    choices = {
        "display": [
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
            "/usr/share/fonts/truetype/liberation2/LiberationSerif-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        ],
        "sans": [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
        ],
        "sans_bold": [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
        ],
    }
    for candidate in choices[family]:
        try:
            return ImageFont.truetype(candidate, max(10, int(size)))
        except OSError:
            continue
    return ImageFont.load_default()


def _tracked_width(draw: ImageDraw.ImageDraw, text: str, font, tracking: int) -> int:
    return sum(int(draw.textlength(char, font=font)) for char in text) + max(0, len(text) - 1) * tracking


def _draw_tracked(draw: ImageDraw.ImageDraw, xy, text: str, font, fill, tracking: int = 2) -> None:
    x, y = xy
    for char in text:
        draw.text((x, y), char, font=font, fill=fill)
        x += int(draw.textlength(char, font=font)) + tracking


def _gold_text(image: Image.Image, text: str, font, y: int, tracking: int, shadow: bool = True) -> None:
    """Render crisp tracked lettering with a restrained metallic-gold gradient."""
    mask = Image.new("L", image.size, 0)
    md = ImageDraw.Draw(mask)
    width = _tracked_width(md, text, font, tracking)
    x = (image.width - width) // 2
    md_cursor = x
    for char in text:
        md.text((md_cursor, y), char, font=font, fill=255, stroke_width=0)
        md_cursor += int(md.textlength(char, font=font)) + tracking
    if shadow:
        shadow = Image.new("RGBA", image.size, (0, 0, 0, 0))
        shadow_mask = mask.point(lambda value: int(value * 0.45))
        shadow_layer = Image.new("RGBA", image.size, (0, 0, 0, 150))
        shadow_layer.putalpha(shadow_mask)
        shadow.alpha_composite(shadow_layer, (0, 4))
        image_rgba = image.convert("RGBA")
        image_rgba.alpha_composite(shadow)
        image.paste(image_rgba.convert("RGB"))
    gold = Image.new("RGB", image.size, GOLD_MID)
    gp = gold.load()
    for yy in range(max(0, y), min(image.height, y + max(1, font.size * 2))):
        t = (yy - y) / max(1, font.size * 2)
        if t < 0.42:
            u = t / 0.42
            color = tuple(round(GOLD_TOP[i] * (1-u) + GOLD_MID[i] * u) for i in range(3))
        else:
            u = (t - 0.42) / 0.58
            color = tuple(round(GOLD_MID[i] * (1-u) + GOLD_LOW[i] * u) for i in range(3))
        for xx in range(image.width):
            gp[xx, yy] = color
    image.paste(gold, (0, 0), mask)


def _center_text(draw: ImageDraw.ImageDraw, text: str, font, y: int, fill, tracking: int = 0) -> None:
    width = _tracked_width(draw, text, font, tracking)
    _draw_tracked(draw, ((draw.im.size[0] - width) // 2, y), text, font, fill, tracking)


def _draw_emblem(draw: ImageDraw.ImageDraw, cx: int, cy: int, radius: int, scale: float) -> None:
    """A minimal compass/trace monogram above the wordmark."""
    gold = (218, 174, 91)
    pale = (255, 232, 177)
    draw.ellipse((cx-radius, cy-radius, cx+radius, cy+radius), outline=gold, width=max(2, round(2*scale)))
    inner = int(radius * 0.72)
    draw.ellipse((cx-inner, cy-inner, cx+inner, cy+inner), outline=(111, 83, 47), width=max(1, round(scale)))
    # Open-path U/compass mark: distinctive without adding another word.
    points = [
        (cx-int(radius*.35), cy-int(radius*.38)),
        (cx-int(radius*.35), cy+int(radius*.18)),
        (cx-int(radius*.20), cy+int(radius*.38)),
        (cx+int(radius*.22), cy+int(radius*.38)),
        (cx+int(radius*.35), cy+int(radius*.18)),
        (cx+int(radius*.35), cy-int(radius*.38)),
    ]
    draw.line(points, fill=pale, width=max(3, round(4*scale)), joint="curve")
    draw.line((cx, cy-int(radius*.58), cx, cy-int(radius*.34)), fill=gold, width=max(2, round(2*scale)))


def create_brand_end_card(path: Path, aspect: str) -> Path:
    """Create a refined charcoal-and-metallic-gold outro for the requested aspect."""
    if aspect not in SIZES:
        raise ValueError("Unsupported UNTRACED end-card aspect: " + str(aspect))
    width, height = SIZES[aspect]
    image = Image.new("RGB", (width, height))
    pixels = image.load()
    for y in range(height):
        t = y / max(1, height - 1)
        shade = int(8 + 10 * t)
        for x in range(width):
            dx = (x - width * 0.5) / (width * 0.78)
            dy = (y - height * 0.40) / (height * 0.72)
            glow = max(0.0, 1.0 - (dx * dx + dy * dy))
            warm = int(8 * glow)
            pixels[x, y] = (shade + warm, shade + int(warm*.82), shade + int(warm*.42) + 2)

    scale = min(width / 720, height / 1280)

    # Add an original cinematic background illustration: soft gold bokeh,
    # atmospheric light rays and fine orbit arcs. It is generated locally,
    # so production does not depend on remote image URLs or external assets.
    atmosphere = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    ad = ImageDraw.Draw(atmosphere)
    rng = random.Random(20261205)
    for index in range(34):
        x = rng.randint(-width // 10, width + width // 10)
        y = rng.randint(-height // 10, height + height // 10)
        radius = rng.randint(max(3, int(3 * scale)), max(5, int(27 * scale)))
        alpha = rng.randint(12, 42)
        ad.ellipse((x-radius, y-radius, x+radius, y+radius),
                   fill=(230, 177, 91, alpha))
    atmosphere = atmosphere.filter(ImageFilter.GaussianBlur(max(2, int(13 * scale))))
    image = Image.alpha_composite(image.convert("RGBA"), atmosphere).convert("RGB")

    draw = ImageDraw.Draw(image)
    cx, cy = width // 2, height // 2
    # Fine radial rays are deliberately subtle so the wordmark stays dominant.
    ray_layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    rd = ImageDraw.Draw(ray_layer)
    focal_y = int(height * 0.36)
    for degrees in range(205, 336, 13):
        angle = math.radians(degrees)
        reach = max(width, height) * 1.15
        ex = cx + int(math.cos(angle) * reach)
        ey = focal_y + int(math.sin(angle) * reach)
        rd.line((cx, focal_y, ex, ey), fill=(224, 174, 91, 12), width=max(1, int(scale)))
    ray_layer = ray_layer.filter(ImageFilter.GaussianBlur(max(2, int(5 * scale))))
    image = Image.alpha_composite(image.convert("RGBA"), ray_layer).convert("RGB")
    draw = ImageDraw.Draw(image)
    # Elegant orbit rings frame the brand without competing with its lettering.
    ring_box = (int(width*.18), int(height*.12), int(width*.82), int(height*.88))
    draw.arc(ring_box, start=202, end=338, fill=(104, 78, 43), width=max(1, int(scale)))
    draw.arc((int(width*.22), int(height*.16), int(width*.78), int(height*.84)),
             start=22, end=158, fill=(74, 61, 43), width=max(1, int(scale)))
    # Keep the complete composition balanced on landscape, vertical and feed crops.
    emblem_r = max(22, round(39 * scale))
    emblem_y = cy - round(235 * scale)
    _draw_emblem(draw, cx, emblem_y, emblem_r, scale)

    brand_font = _font(round(66 * scale), "display")
    brand_y = cy - round(165 * scale)
    _gold_text(image, "UNTRACED", brand_font, brand_y, max(1, round(2.2 * scale)))
    draw = ImageDraw.Draw(image)

    byline_font = _font(round(15 * scale), "sans_bold")
    _center_text(draw, "B Y   P R A T I K", byline_font, brand_y + round(80*scale),
                 (214, 207, 190), 0)

    divider_y = brand_y + round(119 * scale)
    divider_w = round(166 * scale)
    draw.rounded_rectangle(
        (cx-divider_w//2, divider_y, cx+divider_w//2, divider_y+max(2, round(2*scale))),
        radius=max(1, round(scale)), fill=(194, 145, 66)
    )
    # Small diamond accents make the gold line feel like a deliberate brand device.
    d = max(2, round(4*scale))
    for px in (cx-divider_w//2, cx+divider_w//2):
        draw.polygon([(px, divider_y-d), (px+d, divider_y), (px, divider_y+d), (px-d, divider_y)],
                     fill=(245, 211, 143))

    tagline_font = _font(round(16*scale), "sans")
    tagline = "STORIES THAT STAY WITH YOU"
    _center_text(draw, tagline, tagline_font, divider_y + round(31*scale),
                 (195, 190, 181), max(1, round(1.1*scale)))

    cta_font = _font(round(19*scale), "sans_bold")
    button_w, button_h = round(250*scale), round(58*scale)
    button_top = divider_y + round(82*scale)
    draw.rounded_rectangle(
        (cx-button_w//2, button_top, cx+button_w//2, button_top+button_h),
        radius=round(13*scale), fill=(135, 91, 39), outline=(239, 205, 139),
        width=max(1, round(2*scale))
    )
    draw.rounded_rectangle(
        (cx-button_w//2+round(3*scale), button_top+round(3*scale),
         cx+button_w//2-round(3*scale), button_top+button_h-round(3*scale)),
        radius=round(10*scale), outline=(210, 171, 101), width=max(1, round(scale))
    )
    _center_text(draw, "SUBSCRIBE", cta_font,
                 button_top + (button_h - cta_font.size)//2 - round(2*scale),
                 (255, 248, 231), max(1, round(1.4*scale)))

    footer_font = _font(round(12*scale), "sans")
    _center_text(draw, "FOR MORE ANIME STORIES", footer_font,
                 button_top + button_h + round(24*scale), (153, 151, 147),
                 max(1, round(1.0*scale)))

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
    workdir.mkdir(parents=True, exist_ok=True)
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Persist the three deterministic PNG masters in the workspace cache.
    # GitHub Actions restores this directory between render jobs, so the card is
    # generated only on a cache miss and reused for every later video.
    cache_dir = Path(__file__).resolve().parent / "assets" / "end_cards"
    cache_dir.mkdir(parents=True, exist_ok=True)
    card = create_brand_end_card(
        cache_dir / ("untraced_end_card_" + aspect.replace(":", "x") + ".png"),
        aspect,
    )
    outro = workdir / ("untraced_outro_" + aspect.replace(":", "x") + ".mp4")
    subprocess.run([
        "ffmpeg", "-hide_banner", "-y", "-loop", "1", "-i", str(card),
        "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
        "-t", "2.8", "-r", "24", "-vf", f"scale={width}:{height},setsar=1,format=yuv420p",
        "-c:v", "libx264", "-preset", "superfast", "-crf", "25", "-threads", "0",
        "-c:a", "aac", "-b:a", "192k", "-shortest", str(outro)
    ], check=True, capture_output=True, text=True, env=_ffmpeg_subprocess_env())
    # Normalize source audio to stereo; if the story has no audio stream, add silence
    # rather than failing the entire render during concat.
    probe = subprocess.run([
        "ffprobe", "-v", "error", "-select_streams", "a:0",
        "-show_entries", "stream=index", "-of", "csv=p=0", str(source)
    ], check=True, capture_output=True, text=True, env=_ffmpeg_subprocess_env())
    has_audio = bool(probe.stdout.strip())
    if has_audio:
        source_audio = "[0:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo[a0];"
    else:
        duration_probe = subprocess.run([
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", str(source)
        ], check=True, capture_output=True, text=True, env=_ffmpeg_subprocess_env())
        source_duration = float(duration_probe.stdout.strip())
        if source_duration <= 0:
            raise ValueError("Rendered source video has an invalid duration.")
        source_audio = (
            "anullsrc=channel_layout=stereo:sample_rate=48000,"
            f"atrim=duration={source_duration:.6f}[a0];"
        )
    inputs = ["-i", str(source), "-i", str(outro)]
    subprocess.run([
        "ffmpeg", "-hide_banner", "-y", *inputs,
        "-filter_complex",
        f"[0:v]scale={width}:{height},fps=24,format=yuv420p,setsar=1[v0];"
        "[1:v]fps=24,format=yuv420p,setsar=1[v1];"
        + source_audio +
        "[1:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo[a1];"
        "[v0][a0][v1][a1]concat=n=2:v=1:a=1[v][a]",
        "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "superfast",
        "-crf", "25", "-threads", "0", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
        str(destination)
    ], check=True, capture_output=True, text=True, env=_ffmpeg_subprocess_env())
    if not destination.is_file() or destination.stat().st_size == 0:
        raise RuntimeError("UNTRACED branded final video was not created.")
    return destination
