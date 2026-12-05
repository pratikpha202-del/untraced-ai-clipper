"""Build layered moonlit bedroom plates for the UNTRACED silent reaction shot."""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter
import math
import random

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "assets" / "emotional_reaction"
OUT.mkdir(parents=True, exist_ok=True)
W, H = 1080, 1920


def save(name, image):
    path = OUT / f"{name}.png"
    image.save(path, optimize=True)
    return f"assets/emotional_reaction/{name}.png"


def main():
    # Deep blue bedroom wall with a warm, low bedside lamp and headboard.
    room = Image.new("RGBA", (W, H))
    px = room.load()
    for y in range(H):
        t = y / H
        c = (int(8 + 7*t), int(15 + 11*t), int(34 + 15*t), 255)
        for x in range(W):
            vignette = max(0, 1 - (((x-W*.5)/(W*.8))**2 + ((y-H*.45)/(H*.9))**2))
            px[x, y] = (min(255, c[0] + int(5*vignette)),
                        min(255, c[1] + int(7*vignette)),
                        min(255, c[2] + int(10*vignette)), 255)
    d = ImageDraw.Draw(room)
    # Subtle plaster grain: low-frequency deterministic texture, not random frame noise.
    grain = Image.new("L", (W // 4, H // 4))
    rng = random.Random(17)
    grain.putdata([rng.randrange(92, 164) for _ in range((W // 4) * (H // 4))])
    grain = grain.resize((W, H), Image.Resampling.BICUBIC).filter(ImageFilter.GaussianBlur(1.2))
    texture = Image.new("RGBA", (W, H), (150, 165, 190, 0))
    texture.putalpha(grain.point(lambda value: round((value - 92) * 0.10)))
    room.alpha_composite(texture)
    save("room_base", room)

    # Separate warm lamp spill layer for controlled background compositing.
    lamp_spill = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    spill_draw = ImageDraw.Draw(lamp_spill)
    spill_draw.polygon([(900, 700), (1010, 700), (1080, 1450), (620, 1460)],
                       fill=(255, 170, 104, 42))
    spill_draw.ellipse((760, 630, 1080, 1120), fill=(255, 186, 120, 35))
    lamp_spill = lamp_spill.filter(ImageFilter.GaussianBlur(92))
    save("lamp_spill", lamp_spill)

    # Mid-depth furniture/practical-light plane, separated from the wall so it
    # participates in camera parallax instead of being painted into a flat plate.
    furniture = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(furniture)
    d.rectangle((0, 1390, W, H), fill=(10, 14, 27, 255))
    d.rounded_rectangle((90, 1190, 990, 1530), radius=36, fill=(25, 34, 54, 255), outline=(65, 77, 103, 255), width=8)
    d.line((120, 1240, 960, 1240), fill=(93, 104, 128, 170), width=5)
    # Warm bedside lamp with a local spill and a contact shadow under the shade.
    d.ellipse((790, 600, 1050, 930), fill=(255, 183, 105, 20))
    d.rectangle((905, 690, 932, 1015), fill=(37, 37, 48, 255))
    d.ellipse((897, 1002, 940, 1024), fill=(4, 7, 15, 170))
    d.polygon([(845, 735), (995, 735), (965, 610), (875, 610)], fill=(199, 157, 113, 255))
    d.line((865, 736, 978, 736), fill=(78, 60, 52, 180), width=5)
    d.ellipse((870, 590, 970, 630), fill=(255, 222, 170, 255))
    d.ellipse((885, 620, 955, 710), fill=(255, 207, 142, 28))
    save("wall_furniture", furniture)

    # Moon and distant city are confined to the window opening.
    city = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(city)
    d.rectangle((145, 315, 515, 1095), fill=(7, 18, 42, 255))
    d.ellipse((340, 405, 455, 520), fill=(225, 231, 235, 245))
    d.ellipse((372, 386, 477, 495), fill=(7, 18, 42, 255))
    for i, (x, width, height) in enumerate([(150, 74, 260), (228, 95, 390), (330, 70, 300), (405, 95, 440), (500, 48, 270)]):
        top = 1090 - height
        d.rectangle((x, top, x+width, 1095), fill=(8, 15, 31, 255))
        for wy in range(top+28, 1080, 48):
            for wx in range(x+14, x+width-8, 24):
                if (wx//7 + wy//9 + i) % 3:
                    d.rounded_rectangle((wx, wy, wx+7, wy+14), radius=2, fill=(125, 170, 206, 125))
    for i in range(34):
        x = 160 + (i*71) % 345
        y = 335 + (i*113) % 710
        d.ellipse((x, y, x+3, y+3), fill=(190, 210, 235, 150))
    city = city.filter(ImageFilter.GaussianBlur(0.5))
    save("moon_city", city)

    # Window frame and soft curtains sit in front of the distant view.
    window = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(window)
    d.rectangle((118, 285, 540, 1120), outline=(40, 48, 67, 255), width=28)
    d.line((330, 300, 330, 1105), fill=(43, 53, 72, 255), width=15)
    d.line((130, 700, 528, 700), fill=(43, 53, 72, 255), width=15)
    d.rounded_rectangle((95, 260, 560, 310), radius=12, fill=(28, 35, 54, 255))
    d.polygon([(75, 300), (185, 300), (205, 1115), (80, 1135)], fill=(30, 43, 68, 240))
    d.polygon([(485, 300), (590, 300), (570, 1135), (465, 1115)], fill=(25, 38, 62, 235))
    for x in (110, 135, 510, 540):
        d.line((x, 335, x+10, 1080), fill=(86, 103, 133, 80), width=5)
    save("window_curtains", window)

    # Foreground duvet masks the lower legs, making the composition read as a bed shot.
    bed = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(bed)
    d.polygon([(0, 1515), (220, 1455), (530, 1480), (790, 1440), (1080, 1490), (1080, 1920), (0, 1920)],
              fill=(25, 39, 64, 255))
    d.line((0, 1535, 250, 1490, 540, 1515, 810, 1475, 1080, 1525), fill=(92, 111, 145, 180), width=8)
    d.arc((90, 1510, 610, 1850), 195, 330, fill=(66, 85, 119, 150), width=7)
    d.arc((520, 1490, 1030, 1840), 205, 345, fill=(66, 85, 119, 150), width=7)
    save("bed_foreground", bed)
    print({"assets": ["room_base.png", "wall_furniture.png", "moon_city.png", "window_curtains.png", "bed_foreground.png"]})


if __name__ == "__main__":
    main()
