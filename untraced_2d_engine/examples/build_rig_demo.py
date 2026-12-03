"""Generate a reusable, transparent-layer anime-style character rig locally.

All layers are authored with Pillow. No hosted image generation, subscriptions, or credits.
Coordinates are authored on one 360x720 character canvas, then cropped while preserving
their center offsets so the renderer can animate each part independently.
"""
from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "assets" / "hero_rig"
ASSETS.mkdir(parents=True, exist_ok=True)
W, H = 360, 720
SKIN = (205, 151, 119, 255)
HAIR = (19, 23, 34, 255)
JACKET = (26, 42, 69, 255)
PANTS = (28, 38, 59, 255)
SHOE = (218, 225, 230, 255)


def save_layer(name, painter):
    canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    painter(ImageDraw.Draw(canvas))
    bounds = canvas.getbbox()
    if not bounds:
        raise RuntimeError(f"empty rig layer: {name}")
    cropped = canvas.crop(bounds)
    path = ASSETS / f"{name}.png"
    cropped.save(path)
    left, top, right, bottom = bounds
    return {
        "id": name,
        "asset": f"assets/hero_rig/{name}.png",
        "x": (left + right) / 2 - W / 2,
        "y": (top + bottom) / 2 - H / 2,
        "scale": 1,
        "rotation": 0,
        "opacity": 1,
    }


def paint_head(d):
    d.ellipse((112, 86, 151, 150), fill=SKIN)
    d.ellipse((211, 86, 250, 150), fill=SKIN)
    d.ellipse((126, 58, 236, 250), fill=(205, 151, 119, 255))
    d.pieslice((113, 32, 249, 205), 180, 360, fill=HAIR)
    d.polygon([(119,112),(111,59),(145,26),(180,42),(210,18),(251,67),
               (240,133),(219,98),(194,124),(180,82),(153,125),(137,93)], fill=HAIR)
    d.line((143,143,165,139), fill=(48,38,37,255), width=4)
    d.line((194,139,216,143), fill=(48,38,37,255), width=4)
    d.ellipse((147,148,165,165), fill=(25,34,48,255))
    d.ellipse((195,148,213,165), fill=(25,34,48,255))
    d.arc((164,177,198,205), 10, 165, fill=(106,51,57,255), width=4)


def paint_torso(d):
    d.rounded_rectangle((145,245,220,335), radius=24, fill=SKIN)
    d.polygon([(108,300),(150,278),(213,278),(258,306),(283,500),(78,500)], fill=JACKET)
    d.polygon([(150,285),(182,330),(211,285),(198,420),(170,420)], fill=(225,224,216,255))
    d.line((182,333,182,492), fill=(95,120,148,255), width=5)
    d.line((105,322,139,350,121,379), fill=(100,129,157,255), width=5)
    d.line((259,322,225,350,244,379), fill=(100,129,157,255), width=5)
    d.ellipse((175,445,187,457), fill=(205,181,132,255))


def paint_left_arm(d):
    d.polygon([(107,315),(76,330),(47,480),(73,495),(128,370)], fill=JACKET)
    d.ellipse((48,474,82,514), fill=SKIN)


def paint_right_arm(d):
    d.polygon([(255,315),(286,335),(312,474),(287,491),(235,370)], fill=JACKET)
    d.ellipse((278,472,312,512), fill=SKIN)


def paint_left_leg(d):
    d.polygon([(118,470),(177,470),(169,654),(142,685),(104,677)], fill=PANTS)
    d.rounded_rectangle((91,665,166,705), radius=15, fill=SHOE)


def paint_right_leg(d):
    d.polygon([(188,470),(245,470),(258,654),(287,680),(268,696),(216,682)], fill=PANTS)
    d.rounded_rectangle((229,670,301,710), radius=15, fill=SHOE)


def main():
    parts = [
        save_layer("head", paint_head),
        save_layer("torso", paint_torso),
        save_layer("left_arm", paint_left_arm),
        save_layer("right_arm", paint_right_arm),
        save_layer("left_leg", paint_left_leg),
        save_layer("right_leg", paint_right_leg),
    ]
    # Keep body behind limbs and head in a stable, explicit painter order.
    order = ["left_leg", "right_leg", "torso", "left_arm", "right_arm", "head"]
    by_id = {part["id"]: part for part in parts}
    ordered = [by_id[name] for name in order]
    print(f"Generated {len(ordered)} transparent rig layers in {ASSETS}")
    return ordered


if __name__ == "__main__":
    main()
