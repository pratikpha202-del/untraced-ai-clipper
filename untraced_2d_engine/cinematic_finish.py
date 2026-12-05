"""Deterministic cinematic finishing for locally authored college scene plates.

Adds organic surface detail, practical-light bloom, depth shading and restrained
film grain. It is a finishing pass over owned artwork, not an image-generation API.
"""
from __future__ import annotations

import hashlib
import math
import random
from PIL import Image, ImageDraw, ImageFilter, ImageChops, ImageEnhance


def _seed(kind: str) -> int:
    return int.from_bytes(hashlib.sha256(kind.encode("utf-8")).digest()[:4], "big")


def _foliage(draw: ImageDraw.ImageDraw, kind: str) -> None:
    """Break up geometric tree crowns with deterministic leaf clusters."""
    if kind not in {"college_ride", "college_arrival", "walk_to_cafe", "college_end"}:
        return
    for tree_index, (cx, cy, rx, ry) in enumerate(
        ((90, 500, 180, 170), (970, 470, 190, 180), (170, 750, 115, 105), (900, 760, 120, 110))
    ):
        for i in range(54):
            angle = (i * 2.399963 + tree_index * 0.73) % (2 * math.pi)
            radius = 0.18 + 0.76 * ((i * 37 % 53) / 52)
            x = cx + math.cos(angle) * rx * radius
            y = cy + math.sin(angle) * ry * radius
            size = 9 + (i * 13 % 15)
            shade = (i * 17 + tree_index * 29) % 5
            palette = (
                (34, 82, 57, 150), (63, 116, 73, 165), (91, 143, 91, 135),
                (43, 98, 69, 155), (119, 157, 98, 105),
            )
            color = palette[shade]
            draw.ellipse((x-size, y-size*.68, x+size, y+size*.68), fill=color)
            if i % 4 == 0:
                draw.arc((x-size, y-size*.68, x+size, y+size*.68), 195, 325,
                         fill=(178, 190, 128, 95), width=2)


def _architectural_detail(draw: ImageDraw.ImageDraw, kind: str) -> None:
    if kind in {"college_ride", "college_arrival", "walk_to_cafe", "college_end"}:
        # Recessed facade panels and subtle masonry seams.
        for y in (365, 690, 930):
            draw.line((270, y, 810, y), fill=(130, 132, 122, 48), width=3)
        for x in (275, 420, 660, 805):
            draw.line((x, 330, x, 1015), fill=(255, 246, 218, 45), width=3)
        for x in (300, 680):
            draw.line((x+8, 420, x+8, 610), fill=(226, 237, 226, 115), width=5)
            draw.line((x+18, 420, x+18, 610), fill=(47, 75, 91, 75), width=3)
        # Road edge highlights and fine perspective surface joints.
        for y in (1260, 1450, 1660, 1840):
            half = int((y - 1020) * .20)
            draw.line((540-half, y, 540+half, y), fill=(164, 169, 164, 24), width=2)
    else:
        # Window reflections, tile seams and warm wood grain.
        for x in (70, 365, 700):
            draw.line((x+18, 205, x+220, 205), fill=(245, 237, 215, 55), width=4)
            draw.line((x+16, 230, x+16, 710), fill=(231, 239, 224, 48), width=3)
            draw.line((x+228, 230, x+228, 710), fill=(231, 239, 224, 35), width=3)
        for y in (875, 930, 985, 1040):
            draw.line((0, y, 1080, y), fill=(221, 172, 117, 25), width=2)
        for x in range(35, 1080, 110):
            draw.line((x, 1145, x+18, 1910), fill=(222, 211, 190, 18), width=2)


def _bloom(image: Image.Image, kind: str) -> Image.Image:
    overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    if kind in {"cafe_counter", "cafe_talk"}:
        centers = ((230, 230, 250), (540, 240, 270), (850, 230, 250))
        color = (255, 190, 112, 48)
    else:
        centers = ((920, 330, 320), (120, 260, 230))
        color = (255, 218, 165, 34)
    for x, y, radius in centers:
        d.ellipse((x-radius, y-radius, x+radius, y+radius), fill=color)
    glow = overlay.filter(ImageFilter.GaussianBlur(95))
    return Image.alpha_composite(image.convert("RGBA"), glow)


def finish_college_plate(image: Image.Image, kind: str) -> Image.Image:
    """Add deterministic depth cues and texture while preserving source dimensions."""
    if image.size != (1080, 1920):
        raise ValueError("college plate must be 1080x1920")
    base = image.convert("RGBA")
    detail = Image.new("RGBA", base.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(detail, "RGBA")
    _foliage(draw, kind)
    _architectural_detail(draw, kind)
    base = Image.alpha_composite(base, detail)
    base = _bloom(base, kind)

    # Restrained edge falloff helps separate the center action without crushing blacks.
    # Compute the smooth radial mask at quarter resolution, then upscale.
    # This avoids millions of Python-level pixel operations per background plate.
    mask_size = (base.width // 4, base.height // 4)
    vignette = Image.new("L", mask_size, 255)
    pixels = vignette.load()
    for y in range(mask_size[1]):
        ny = (y - mask_size[1] / 2) / (mask_size[1] / 2)
        for x in range(mask_size[0]):
            nx = (x - mask_size[0] / 2) / (mask_size[0] / 2)
            distance = min(1.0, math.sqrt(nx * nx * 0.72 + ny * ny * 0.48))
            pixels[x, y] = round(255 - 34 * distance ** 2)
    vignette = vignette.resize(base.size, Image.Resampling.BICUBIC)
    shade = Image.new("RGBA", base.size, (12, 18, 29, 0))
    shade.putalpha(ImageChops.invert(vignette).point(lambda value: round(value * 0.48)))
    base = Image.alpha_composite(base, shade)

    # Very fine, seeded film grain avoids synthetic banding but stays below line art.
    # Pillow's effect_noise uses process-global randomness, so identical renders
    # differed between runs. Build a seeded micro-texture tile instead.
    rng = random.Random(_seed(kind))
    tile_size = (256, 256)
    tile_bytes = bytes(rng.randrange(256) for _ in range(tile_size[0] * tile_size[1]))
    noise = Image.frombytes("L", tile_size, tile_bytes).resize(base.size, Image.Resampling.BICUBIC)
    grain = Image.merge("RGBA", (noise, noise, noise, Image.new("L", base.size, 12)))
    base = Image.alpha_composite(base, grain)
    return base.convert("RGB")
