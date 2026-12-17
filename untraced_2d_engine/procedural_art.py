"""Deterministic, image-provider-free scene artwork for the owned 2D renderer.

This creates original procedural backgrounds and reusable character illustrations from
structured scene descriptions. It is a stylized fallback, not a generative image model.
"""
from __future__ import annotations

import hashlib
import copy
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



def _is_ancient_india_scene(description: str) -> bool:
    """Recognize historical South-Asian settings before modern scene heuristics."""
    text = str(description or "").lower()
    markers = (
        "ancient india", "ancient indian", "500 bce", "2500 years ago",
        "takshashila", "taxila", "gurukul", "gurukula", "ashram",
        "vedic", "maurya", "uttarapatha", "ancient university",
        "central india", "central indian", "madhya pradesh", "indian temple",
        "17th century central india", "17th-century central india",
        "प्राचीन भारत", "तक्षशिला", "गुरुकुल", "आश्रम", "आचार्य",
        "मध्य भारत", "मध्य भारतीय", "मध्य प्रदेश", "भारतीय मंदिर", "१७ व्या शतकातील", "१७व्या शतकातील",
        "शिष्य", "उत्तरापथ", "वैदिक", "प्राचीन काळ",
    )
    return any(marker in text for marker in markers)

def _detect_world_theme(description: str) -> str:
    """Select a deterministic visual world without changing approved story content."""
    text = str(description or "").casefold()
    if _is_ancient_india_scene(text):
        return "historical_ancient"
    horror_markers = (
        "horror", "haunted", "ghost", "paranormal", "cemetery", "graveyard",
        "creepy", "spooky", "dark_horror",
        "भयकथा", "भूत", "भुताटकी", "भय", "भीती", "डर", "भयानक", "भितीदायक",
        "स्मशान", "कब्रिस्तान", "हवेली", "डरावना",
    )
    if any(marker in text for marker in horror_markers):
        return "dark_horror"
    return "modern_urban"



def _draw_ancient_india_background(description: str, image: Image.Image, night: bool) -> None:
    """Draw a period-safe ancient Indian environment without modern transport or skyline."""
    text = str(description or "").lower()
    w, h = SIZE
    sky = (20, 31, 48, 255) if night else (125, 157, 170, 255)
    ground = (55, 48, 36, 255) if night else (139, 112, 75, 255)
    image = image.convert("RGBA")
    d = ImageDraw.Draw(image, "RGBA")
    d.rectangle((0, 0, w, h), fill=sky)
    d.ellipse((390, 105, 470, 185), fill=(238, 220, 170, 180) if night else (255, 222, 157, 220))
    d.polygon([(0, 470), (90, 360), (180, 455), (290, 335), (410, 455), (540, 350), (540, 740), (0, 740)], fill=(48, 68, 61, 255))
    forest = any(word in text for word in ("forest", "jungle", "woods", "gurukul", "gurukula", "ashram", "वन", "जंगल", "गुरुकुल", "आश्रम"))
    river = any(word in text for word in ("river", "snan", "bathing", "ghat", "नदी", "स्नान", "घाट"))
    university = any(word in text for word in ("takshashila", "taxila", "university", "gate", "तक्षशिला", "विद्यापीठ", "द्वार"))
    temple = any(word in text for word in ("temple", "mandir", "देवालय", "मंदिर"))
    caravan = any(word in text for word in ("caravan", "campfire", "bullock cart", "कारवां", "बैलगाड़ी", "शिबिर"))
    mountain = any(word in text for word in ("mountain pass", "rocky pass", "gandhara hills", "पर्वतीय", "पहाड़ी दर्रा", "डोंगरघाट"))
    archery = any(word in text for word in ("archery", "bow practice", "धनुर्विद्या", "तीरंदाजी"))
    courtyard = any(word in text for word in ("courtyard", "assembly", "amphitheater", "सभा", "प्रांगण", "शिष्य"))
    gate = any(word in text for word in ("lion gate", "stone gate", "torana", "प्रवेशद्वार", "सिंहद्वार"))
    yajna = any(word in text for word in ("yajna", "sacred fire", "यज्ञ", "अग्निहोत्र"))
    if temple:
        # Central Indian stone temple silhouette: one tall shikhara, a mandapa
        # with carved pillars and a stepped plinth; deliberately not a pagoda.
        d.rectangle((0, 650, 540, 960), fill=(112, 86, 58, 255))
        d.rectangle((70, 560, 470, 755), fill=(139, 111, 77, 255), outline=(70, 55, 39, 255), width=8)
        d.polygon([(175, 565), (190, 350), (225, 230), (270, 165), (315, 230), (350, 350), (365, 565)],
                  fill=(145, 116, 80, 255), outline=(67, 52, 38, 255))
        for y in (285, 345, 405, 465, 525):
            d.arc((195 - (y-285)//3, y-24, 345 + (y-285)//3, y+28), 180, 360,
                  fill=(190, 157, 111, 255), width=5)
        d.rectangle((230, 585, 310, 755), fill=(30, 29, 27, 255))
        for x in (105, 160, 380, 435):
            d.rectangle((x, 575, x+20, 755), fill=(171, 141, 101, 255), outline=(78, 61, 43, 255), width=3)
            d.ellipse((x-5, 560, x+25, 590), fill=(194, 162, 118, 255))
        for y in (760, 800, 840):
            d.line((45, y, 495, y), fill=(180, 145, 99, 255), width=10)
        d.polygon([(145, 960), (185, 820), (355, 820), (395, 960)], fill=(91, 68, 47, 255))
    elif caravan:
        d.rectangle((0, 600, 540, 960), fill=(65, 49, 39, 255))
        d.ellipse((190, 650, 350, 810), fill=(255, 122, 42, 105))
        d.polygon([(215, 800), (270, 635), (325, 800)], fill=(255, 157, 56, 225))
        for x in (85, 375):
            d.rectangle((x, 570, x+95, 735), fill=(105, 75, 48, 255), outline=(53, 43, 34, 255), width=5)
            d.ellipse((x+8, 705, x+48, 745), outline=(35, 30, 25, 255), width=8)
            d.ellipse((x+52, 705, x+92, 745), outline=(35, 30, 25, 255), width=8)
        for i in range(18):
            x = (i * 67 + 31) % w
            y = 430 + (i * 37) % 300
            d.ellipse((x, y, x+5, y+5), fill=(255, 190, 106, 150))
    elif mountain:
        d.polygon([(0, 720), (80, 300), (175, 620), (290, 230), (420, 650), (510, 340), (540, 720), (540, 960), (0, 960)], fill=(91, 92, 83, 255))
        d.polygon([(0, 790), (180, 620), (300, 770), (430, 600), (540, 760), (540, 960), (0, 960)], fill=(116, 91, 65, 255))
        d.polygon([(205, 960), (250, 720), (300, 720), (385, 960)], fill=(145, 111, 73, 255))
        for x, y in ((65, 820), (455, 850), (125, 690), (390, 700)):
            d.ellipse((x, y, x+45, y+26), fill=(74, 73, 66, 255))
    elif archery:
        d.rectangle((0, 650, 540, 960), fill=(143, 111, 72, 255))
        for x in (55, 185, 355, 485):
            d.rectangle((x, 350, x+14, 680), fill=(158, 132, 99, 255))
        for x in (145, 395):
            d.ellipse((x-42, 530, x+42, 700), fill=(176, 126, 69, 255), outline=(79, 56, 39, 255), width=7)
            d.ellipse((x-22, 550, x+22, 680), outline=(224, 193, 133, 255), width=5)
    elif gate:
        d.rectangle((0, 560, 540, 960), fill=(116, 91, 62, 255))
        d.rectangle((35, 300, 505, 770), fill=(151, 126, 91, 255), outline=(76, 63, 48, 255), width=10)
        d.rectangle((165, 415, 375, 770), fill=(24, 29, 31, 255))
        d.arc((155, 315, 385, 560), 180, 360, fill=(219, 184, 123, 255), width=18)
        for x in (75, 440):
            d.ellipse((x-24, 410, x+24, 460), fill=(255, 163, 67, 180))
            d.rectangle((x-8, 450, x+8, 535), fill=(88, 61, 39, 255))
    elif courtyard:
        d.rectangle((0, 600, 540, 960), fill=(139, 113, 78, 255))
        for y in (570, 640, 710):
            d.line((35, y, 505, y), fill=(190, 163, 119, 255), width=12)
        for x in (65, 165, 375, 475):
            d.rectangle((x, 330, x+18, 690), fill=(170, 143, 105, 255))
            d.ellipse((x-8, 315, x+28, 350), fill=(191, 161, 119, 255))
        for x in (210, 260, 310):
            d.ellipse((x, 745, x+22, 765), fill=(45, 39, 32, 255))
    elif river:
        d.polygon([(0, 590), (540, 555), (540, 960), (0, 960)], fill=(57, 105, 121, 255))
        d.polygon([(0, 550), (540, 515), (540, 610), (0, 650)], fill=(112, 139, 113, 255))
        for y in (660, 715, 780, 850):
            d.line((30, y, 510, y-18), fill=(183, 165, 128, 220), width=7)
        for x in (70, 455):
            d.line((x, 310, x+8, 640), fill=(66, 49, 35, 255), width=18)
            d.ellipse((x-65, 245, x+75, 365), fill=(35, 67, 48, 255))
    elif university:
        d.rectangle((0, 560, 540, 960), fill=ground)
        d.rectangle((35, 330, 505, 700), fill=(137, 113, 82, 255), outline=(77, 66, 52, 255), width=8)
        d.rectangle((155, 390, 385, 700), fill=(36, 38, 38, 255))
        d.rectangle((185, 430, 355, 700), fill=(15, 23, 27, 255))
        for x in (70, 125, 415, 470):
            d.rectangle((x, 390, x+22, 680), fill=(170, 143, 105, 255))
            d.ellipse((x-8, 375, x+30, 405), fill=(190, 160, 118, 255))
        d.polygon([(25, 345), (270, 235), (515, 345)], fill=(105, 83, 61, 255))
        for x, y in ((18, 515), (405, 490)):
            d.rectangle((x, y, x+115, y+170), fill=(117, 92, 66, 255))
            d.polygon([(x-8, y+8), (x+57, y-48), (x+123, y+8)], fill=(86, 69, 52, 255))
        d.polygon([(0, 820), (170, 735), (340, 760), (540, 700), (540, 960), (0, 960)], fill=(108, 82, 53, 255))
    else:
        d.rectangle((0, 610, 540, 960), fill=ground)
        for x, y, scale in ((35, 500, 0.82), (350, 455, 1.0)):
            bw, bh = int(145*scale), int(118*scale)
            d.rectangle((x, y, x+bw, y+bh), fill=(126, 91, 57, 255), outline=(71, 54, 39, 255), width=4)
            d.polygon([(x-18, y+8), (x+bw//2, y-70*scale), (x+bw+18, y+8)], fill=(105, 78, 48, 255), outline=(61, 48, 35, 255))
            d.rectangle((x+bw//2-18, y+bh-65, x+bw//2+18, y+bh), fill=(29, 27, 24, 255))
        d.polygon([(205, 960), (245, 675), (295, 675), (365, 960)], fill=(105, 78, 49, 255))
        for index in range(11):
            x = (index * 83 + 17) % w
            trunk_h = 250 + (index * 43) % 240
            d.rectangle((x, 420, x+13, 420+trunk_h), fill=(65, 48, 34, 255))
            d.ellipse((x-54, 340-(index % 3)*25, x+74, 480), fill=(34, 70+(index % 4)*5, 43, 235))
        for y in (730, 780):
            d.line((0, y, 150, y-8), fill=(91, 66, 43, 255), width=7)
        for x in range(15, 155, 34):
            d.line((x, 700, x, 820), fill=(79, 57, 39, 255), width=6)
    if night:
        for x, y in ((115, 680), (430, 690)):
            d.ellipse((x-15, y-15, x+15, y+15), fill=(255, 177, 83, 120))
    for i in range(28):
        x = (i * 97 + 31) % w
        y = 250 + (i * 61) % 520
        d.ellipse((x, y, x+3, y+3), fill=(238, 216, 166, 105))


def _write_parallax_layers(description: str, root: Path, scene_id: str, world_theme: str) -> list[dict[str, Any]]:
    """Create lightweight transparent depth overlays consumed by engine._scene_background."""
    w, h = SIZE
    layers: list[dict[str, Any]] = []
    far = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    fd = ImageDraw.Draw(far, "RGBA")
    if world_theme == "historical_ancient":
        fd.ellipse((-120, 90, 660, 430), fill=(255, 203, 128, 18))
        fd.polygon([(0, 470), (120, 390), (250, 465), (390, 370), (540, 455), (540, 570), (0, 570)], fill=(205, 188, 150, 22))
    elif world_theme == "dark_horror":
        fd.ellipse((90, 120, 470, 500), fill=(111, 133, 158, 22))
        fd.rectangle((0, 0, w, 260), fill=(10, 13, 27, 18))
    else:
        fd.ellipse((-80, 110, 620, 430), fill=(255, 228, 181, 18))
    far_name = f"image_less/{scene_id}_parallax_far.png"
    far_path = root / far_name
    far_path.parent.mkdir(parents=True, exist_ok=True)
    far.save(far_path)
    layers.append({"asset": far_name, "depth": 0.15, "scale": 2.0, "opacity": 1.0})

    near = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    nd = ImageDraw.Draw(near, "RGBA")
    if world_theme in {"historical_ancient", "dark_horror"}:
        color = (28, 39, 31, 190) if world_theme == "historical_ancient" else (12, 18, 25, 205)
        for side in (-1, 1):
            base_x = 0 if side < 0 else w
            end_x = 145 if side < 0 else w - 145
            nd.line((base_x, 500, end_x, 780), fill=color, width=17)
            for branch_y in (600, 690, 770):
                branch_x = int(base_x + (end_x - base_x) * ((branch_y - 500) / 280))
                nd.ellipse((branch_x - 48, branch_y - 35, branch_x + 55, branch_y + 35), fill=color)
        nd.polygon([(0, 960), (0, 865), (80, 890), (150, 960)], fill=color)
        nd.polygon([(w, 960), (w, 865), (w-80, 890), (w-150, 960)], fill=color)
    else:
        nd.polygon([(0, 960), (0, 900), (130, 925), (220, 960)], fill=(30, 38, 48, 85))
        nd.polygon([(w, 960), (w, 900), (w-130, 925), (w-220, 960)], fill=(30, 38, 48, 85))
    near_name = f"image_less/{scene_id}_parallax_near.png"
    near_path = root / near_name
    near.save(near_path)
    layers.append({"asset": near_name, "depth": 0.95, "scale": 2.0, "opacity": 1.0})
    return layers


def _background(description: str, path: Path, scene_id: str) -> None:
    text = description.lower()
    path.parent.mkdir(parents=True, exist_ok=True)
    world_theme = _detect_world_theme(text)
    night = any(word in text for word in ("night", "dark", "midnight", "रात्र", "अंधार", "रात"))
    if world_theme == "dark_horror":
        night = True
    ancient_india = world_theme == "historical_ancient"
    if ancient_india:
        ancient = Image.new("RGBA", SIZE, (0, 0, 0, 255))
        _draw_ancient_india_background(text, ancient, night)
        ancient.convert("RGB").save(path, quality=94)
        return
    rain = any(word in text for word in ("rain", "rainy", "storm", "पाऊस", "पावस", "बारिश", "बरसात", "वर्षा"))
    train = any(word in text for word in ("train", "rail", "station", "platform", "रेल्वे", "स्टेशन", "ट्रेन", "रेल"))
    fog = any(word in text for word in ("fog", "mist", "धुक", "कोहरा", "धुंध"))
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
        classroom = any(word in text for word in (
            "classroom", "class room", "lecture hall", "college room", "school room",
            "वर्ग", "क्लासरूम", "कक्षा"
        ))
        corridor = any(word in text for word in (
            "corridor", "hallway", "hospital", "clinic", "school hallway", "stairwell",
            "passage", "कॉरिडॉर", "दवाखाना", "रुग्णालय", "अस्पताल", "गलियारा"
        ))
        forest = any(word in text for word in (
            "forest", "woods", "jungle", "tree line", "वन", "जंगल"
        ))
        village = world_theme == "dark_horror" or any(word in text for word in (
            "village", "abandoned house", "haunted house", "mansion", "bungalow",
            "घर", "वाडा", "गाव", "गांव", "मकान", "हवेली"
        ))
        cemetery = any(word in text for word in (
            "cemetery", "graveyard", "grave", "tombstone", "कब्र", "कब्रिस्तान", "स्मशान", "श्मशान"
        ))
        temple = any(word in text for word in (
            "temple", "shrine", "mandir", "देऊळ", "मंदिर"
        ))
        night_room = night and any(word in text for word in (
            "room", "bedroom", "window", "texting", "phone", "खिडकी", "कमरा", "फोन", "मोबाईल", "मोबाइल"
        ))
        if classroom:
            wall = (18, 24, 39, 255) if night else (117, 135, 145, 255)
            d.rectangle((0, 0, w, h), fill=wall)
            d.rectangle((55, 150, 485, 475), fill=(8, 18, 32, 255),
                        outline=(137, 143, 144, 220), width=7)
            d.rectangle((72, 170, 468, 445), fill=(22, 49, 52, 255))
            # Chalk marks and a ledge keep the board readable without tiny text.
            for index in range(7):
                x = 100 + index * 48
                y = 225 + (index % 3) * 44
                d.line((x, y, x+27, y-8), fill=(197, 204, 190, 125), width=3)
            d.rectangle((52, 475, 488, 495), fill=(90, 76, 61, 255))
            for x in (22, 395):
                d.rectangle((x, 120, x+110, 360), fill=(8, 18, 34, 255),
                            outline=(125, 140, 151, 220), width=6)
                d.line((x+55, 120, x+55, 360), fill=(105, 122, 139, 180), width=3)
            # Desk rows recede toward the board; foreground desks are larger.
            for row, y in enumerate((570, 675, 790, 900)):
                scale = 0.55 + row * 0.18
                for x in (75, 270, 465):
                    width = int(100 * scale)
                    height = int(38 * scale)
                    d.polygon([(x-width//2, y), (x+width//2, y),
                               (x+width//2-8, y+height), (x-width//2-8, y+height)],
                              fill=(49, 39, 35, 255), outline=(125, 104, 84, 210))
                    d.line((x-width//2+10, y+height, x-width//2+6, y+height+38*scale),
                           fill=(31, 30, 31, 255), width=max(2, int(4*scale)))
                    d.line((x+width//2-10, y+height, x+width//2-6, y+height+38*scale),
                           fill=(31, 30, 31, 255), width=max(2, int(4*scale)))
            if night:
                glow = Image.new("RGBA", SIZE, (0, 0, 0, 0))
                gd = ImageDraw.Draw(glow)
                gd.ellipse((190, 90, 360, 280), fill=(219, 181, 119, 65))
                im = Image.alpha_composite(im.convert("RGBA"), glow.filter(ImageFilter.GaussianBlur(55)))
                d = ImageDraw.Draw(im, "RGBA")
        elif corridor:
            wall = (19, 24, 39, 255) if night else (112, 121, 126, 255)
            floor = (12, 18, 31, 255) if night else (69, 77, 83, 255)
            d.polygon([(0, 0), (208, 0), (252, 650), (0, 760)], fill=wall)
            d.polygon([(332, 0), (540, 0), (540, 760), (288, 650)], fill=wall)
            d.polygon([(252, 650), (288, 650), (540, 960), (0, 960)], fill=floor)
            # Repeating door frames and converging wall seams create clear depth.
            for side in (0, 1):
                for index, y in enumerate((120, 270, 420, 545)):
                    scale = 1.0 - index * 0.17
                    if side == 0:
                        x = int(28 + index * 43)
                    else:
                        x = int(512 - index * 43)
                    width = int(62 * scale)
                    height = int(145 * scale)
                    d.rectangle((x-width//2, y, x+width//2, y+height),
                                fill=(8, 13, 25, 255), outline=(103, 113, 128, 220), width=max(2, int(5*scale)))
                    d.rectangle((x-width//2+7, y+8, x+width//2-7, y+height-6),
                                outline=(61, 74, 92, 220), width=max(1, int(2*scale)))
                    d.ellipse((x+width//2-14, y+height//2, x+width//2-8, y+height//2+6),
                              fill=(227, 174, 103, 220))
            for y in (95, 235, 380, 520):
                d.ellipse((238, y, 302, y+22), fill=(246, 211, 156, 100))
                d.line((270, y+10, 270, y+55), fill=(159, 173, 188, 110), width=2)
            for y in (710, 785, 870, 940):
                half = (y-640) * 0.88
                d.line((270-half, y, 270+half, y), fill=(117, 126, 137, 110), width=2)
            if night:
                glow = Image.new("RGBA", SIZE, (0, 0, 0, 0))
                gd = ImageDraw.Draw(glow)
                gd.ellipse((210, 60, 330, 230), fill=(225, 185, 120, 75))
                im = Image.alpha_composite(im.convert("RGBA"), glow.filter(ImageFilter.GaussianBlur(48)))
                d = ImageDraw.Draw(im, "RGBA")
        elif forest:
            ground = (13, 25, 28, 255) if night else (39, 76, 61, 255)
            d.rectangle((0, 0, w, h), fill=(9, 19, 28, 255) if night else (48, 83, 91, 255))
            # Layered trunks, canopy silhouettes and a receding path.
            for index in range(13):
                x = (index * 79 + 17) % w
                width = 16 + (index * 11) % 24
                height = 360 + (index * 67) % 360
                shade = 13 + (index * 7) % 20
                d.rectangle((x, h-height, x+width, h), fill=(shade, shade+9, shade+7, 255))
                d.polygon([(x-width*2, h-height+35), (x+width//2, h-height-170),
                           (x+width*3, h-height+40)], fill=(12, 27+index%9, 26+index%8, 245))
                d.line((x+width//2, h-height+70, x+width//2-9, h-120),
                       fill=(45, 61, 47, 170), width=3)
            d.polygon([(0, 720), (170, 620), (270, 665), (390, 610), (540, 735), (540, 960), (0, 960)], fill=ground)
            d.polygon([(230, 960), (258, 720), (282, 720), (340, 960)], fill=(31, 38, 39, 220))
            for index in range(24):
                x = (index * 97 + 31) % w
                y = 360 + (index * 61) % 390
                d.ellipse((x, y, x+4, y+4), fill=(220, 204, 137, 150))
        elif village:
            ground = (19, 25, 31, 255) if night else (99, 111, 89, 255)
            d.rectangle((0, 0, w, h), fill=(12, 20, 34, 255) if night else (113, 151, 173, 255))
            d.polygon([(0, 560), (105, 470), (205, 560), (330, 445), (440, 545), (540, 470),
                       (540, 960), (0, 960)], fill=(22, 37, 40, 255))
            for x, y, scale in ((38, 505, 1.0), (185, 455, 0.8), (360, 490, 1.15)):
                bw, bh = int(115*scale), int(155*scale)
                d.rectangle((x, y, x+bw, y+bh), fill=(27, 28, 33, 255),
                            outline=(91, 83, 72, 230), width=4)
                d.polygon([(x-12, y+18), (x+bw//2, y-55*scale), (x+bw+12, y+18)],
                          fill=(18, 20, 27, 255), outline=(89, 78, 68, 220))
                d.rectangle((x+bw//2-18, y+bh-70, x+bw//2+18, y+bh),
                            fill=(9, 14, 21, 255))
                d.rectangle((x+18, y+42, x+42, y+72),
                            fill=(231, 173, 100, 170) if night else (43, 58, 67, 255))
            d.polygon([(0, 780), (180, 690), (340, 735), (540, 690), (540, 960), (0, 960)], fill=ground)
            d.line((0, 835, 540, 790), fill=(132, 124, 105, 110), width=5)
        elif cemetery:
            d.rectangle((0, 0, w, h), fill=(8, 16, 30, 255) if night else (68, 87, 102, 255))
            d.polygon([(0, 650), (540, 610), (540, 960), (0, 960)], fill=(14, 23, 29, 255))
            d.rectangle((72, 410, 468, 710), fill=(8, 13, 22, 255), outline=(93, 105, 119, 220), width=5)
            for x in range(88, 470, 28):
                d.line((x, 410, x, 710), fill=(111, 120, 131, 210), width=3)
                d.polygon([(x-7, 410), (x, 392), (x+7, 410)], fill=(135, 143, 151, 220))
            for index, x in enumerate((42, 140, 245, 350, 465)):
                y = 720 + (index % 2) * 35
                d.rounded_rectangle((x-27, y-72, x+27, y+12), radius=22,
                                    fill=(45, 51, 58, 255), outline=(119, 124, 129, 190), width=3)
                d.line((x, y-58, x, y-25), fill=(154, 157, 155, 170), width=2)
            for x in (20, 500):
                d.line((x, 300, x-8, 720), fill=(20, 31, 28, 255), width=22)
                d.ellipse((x-85, 210, x+85, 390), fill=(13, 28, 24, 230))
        elif temple:
            d.rectangle((0, 0, w, h), fill=(15, 22, 35, 255) if night else (121, 144, 155, 255))
            d.polygon([(0, 650), (540, 650), (540, 960), (0, 960)], fill=(42, 42, 43, 255))
            d.polygon([(55, 420), (270, 155), (485, 420)], fill=(35, 31, 35, 255),
                      outline=(151, 119, 80, 235))
            d.rectangle((80, 410, 460, 720), fill=(48, 42, 38, 255), outline=(161, 132, 92, 220), width=5)
            for x in (115, 205, 335, 425):
                d.rectangle((x-17, 405, x+17, 720), fill=(112, 91, 69, 255))
                d.ellipse((x-28, 390, x+28, 420), fill=(168, 137, 96, 230))
            d.rectangle((205, 515, 335, 720), fill=(8, 13, 22, 255))
            for y in (745, 795, 850, 910):
                d.line((40, y, 500, y-8), fill=(162, 145, 119, 180), width=7)
            for x in (150, 390):
                d.ellipse((x-24, 560, x+24, 620), fill=(255, 172, 82, 125))
                d.line((x, 600, x, 665), fill=(203, 159, 101, 240), width=5)
        elif night_room:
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
    # Each aspect ratio is rendered in its own temporary workspace. Deep-copy
    # the nested character definitions so generated rig asset paths from one
    # aspect cannot leak into the next aspect's workspace.
    result = copy.deepcopy(project)
    background_only_mode = result.get("background_only_mode") is True
    characters = {} if background_only_mode else (result.get("characters") or {})
    if not isinstance(characters, dict):
        raise ValueError("characters must be an object keyed by stable character ID.")
    if background_only_mode:
        # A background-only documentary render must never inherit Character Bible
        # entries or auto-populate the first character when scene IDs are empty.
        result["characters"] = {}
    compiled_scenes = []
    location_backgrounds: dict[str, dict[str, Any]] = {}
    for index, source in enumerate(project["scenes"], 1):
        if not isinstance(source, dict):
            raise ValueError(f"scene {index} must be an object.")
        scene = dict(source)
        scene_id = str(scene.get("id") or f"scene_{index:03d}")
        description = " ".join(str(project.get(key, "")) for key in ("title", "story_title", "era", "world_theme")) + " " + " ".join(str(scene.get(key, "")) for key in ("visual_description", "narration", "dialogue", "action", "background_description", "era", "story_title", "world_theme"))
        location_id = str(scene.get("location_id") or "").strip()
        location_key = location_id or scene_id
        cached_environment = location_backgrounds.get(location_key)
        if cached_environment:
            world_theme = cached_environment["world_theme"]
            background_name = cached_environment["background"]
            scene["background"] = background_name
            scene["background_layers"] = cached_environment["background_layers"]
            environment = cached_environment["environment"]
            scene["environment"] = environment
            scene["weather_effects"] = weather_effects(environment)
            scene["color_design"] = cached_environment["color_design"]
        else:
            if location_id:
                # Environment art is based on the Character Bible's stable location
                # description, not per-shot actions that can randomly change the set.
                environment_description = " ".join(str(value or "") for value in (
                    project.get("title"), project.get("story_title"), project.get("era"),
                    project.get("world_theme"), scene.get("location_name"),
                    scene.get("environment_lock"),
                ))
            else:
                environment_description = description
            world_theme = _detect_world_theme(environment_description)
            background_name = (
                f"image_less/location_{re.sub(r'[^A-Za-z0-9_-]+', '_', location_id)[:64]}_background.png"
                if location_id else f"image_less/{scene_id}_background.png"
            )
            _background(environment_description, root / background_name, scene_id)
            scene["background"] = background_name
            background_layers = _write_parallax_layers(environment_description, root, scene_id, world_theme)
            scene["background_layers"] = background_layers
            environment = derive_environment(
                environment_description, float(scene.get("duration") or scene.get("duration_seconds") or 6)
            )
            scene["environment"] = environment
            scene["weather_effects"] = weather_effects(environment)
            apply_environment_to_background(root / background_name, environment)
            color_design = resolve_character_palette("", environment_description)
            scene["color_design"] = color_design
            location_backgrounds[location_key] = {
                "world_theme": world_theme,
                "background": background_name,
                "background_layers": background_layers,
                "environment": environment,
                "color_design": color_design,
            }
        scene["world_theme"] = world_theme
        character_ids = [] if background_only_mode else (scene.get("character_ids") or list(characters.keys())[:1])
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
                    root, str(character_id), char_description + " " + description,
                    palette=definition["color_palette"]
                )
            characters[character_id] = definition
            aspect = str(result.get("aspect_ratio") or "9:16")
            canvas_sizes = {"9:16": (1080, 1920), "16:9": (1920, 1080), "4:5": (1080, 1350)}
            if aspect not in canvas_sizes:
                raise ValueError("aspect_ratio must be 9:16, 16:9 or 4:5")
            canvas_width, canvas_height = canvas_sizes[aspect]
            spacing = min(canvas_width * 0.22, 240.0)
            x = canvas_width / 2 + (character_index - (len(character_ids) - 1) / 2) * spacing
            ground_anchor_y = canvas_height * 0.82
            duration = float(scene.get("duration") or scene.get("duration_seconds") or 6)
            action = str(scene.get("action", "")).lower()
            emotion = str(scene.get("emotion") or "neutral")
            is_locomotion = any(word in action for word in ("walk", "run", "sprint", "चल", "धाव"))
            keyframes = (biomechanical_walk_keyframes(x, ground_anchor_y, duration, action)
                         if is_locomotion else
                         [{"time": 0, "x": x, "y": ground_anchor_y, "scale": 1.0},
                          {"time": duration, "x": x, "y": ground_anchor_y, "scale": 1.0}])
            sprite = {
                "id": str(character_id), "character_id": str(character_id),
                "x": x, "y": ground_anchor_y, "scale": 1.0, "keyframes": keyframes,
                "ground_shadow": {"offset_y": 78, "width": 170, "height": 26, "opacity": 0.24, "blur": 10},
                "part_motion": physiology_part_motion(duration, action, emotion,
                                                       int(project.get("fps") or 12)),
                "motion_model": "anatomical_physiology_gait" if is_locomotion else "anatomical_physiology_idle",
            }
            if any(word in description.lower() for word in ("phone", "texting", "text message", "typing", "मेसेज", "फोन")):
                # Cool light from the phone softly reaches the face and hands.
                sprite["character_lights"] = [
                    {"position": [max(0.02, min(0.98, x / canvas_width)), 0.43],
                     "color": [115, 174, 238], "radius": 0.13, "intensity": 0.28},
                    {"position": [max(0.02, min(0.98, x / canvas_width)), 0.58],
                     "color": [104, 163, 226], "radius": 0.10, "intensity": 0.20},
                ]
            sprites.append(sprite)
        vehicle_kind = None if background_only_mode or _is_ancient_india_scene(description) else detect_vehicle_type(description)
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
        if scene.get("subtitle") and scene.get("dialogue") and not scene.get("subtitle_style"):
            scene["subtitle_style"] = {
                "font_path": "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf",
                "font_size": 34,
                "margin_bottom": 86,
            }
        if not isinstance(scene.get("camera"), dict):
            # Convert prose camera directions into real numeric keyframes; the engine
            # cannot animate a descriptive string by itself.
            shot = index % 4
            camera_note = str(scene.get("camera") or "").lower()
            close_up = any(word in description.lower() for word in ("close-up", "close up", "face", "चेहरा", "चेहऱ्या"))
            wide = any(word in description.lower() for word in ("wide shot", "establishing", "landscape", "panorama", "विस्तीर्ण"))
            end_zoom = 0.965 if any(word in camera_note for word in ("pull out", "zoom out", "दूर")) else (1.10 if close_up else (1.025 if wide else (1.065 if shot in (0, 2) else 1.045)))
            end_x = -18.0 if ("pan left" in camera_note or shot == 1) else (18.0 if ("pan right" in camera_note or shot == 3) else 0.0)
            end_y = -8.0 if shot == 2 else 0.0
            scene["camera"] = {"parallax_pixels": 12, "keyframes": [
                {"time": 0, "x": 0, "y": 0, "zoom": 1.0},
                {"time": scene["duration"], "x": end_x, "y": end_y, "zoom": end_zoom},
            ]}
        scene.setdefault("transition_in", "crossfade")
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
    result.setdefault("transition", {"type": "crossfade", "duration": 0.24})
    result["image_less_generated"] = True
    result["image_generation_provider"] = "none"
    return result
