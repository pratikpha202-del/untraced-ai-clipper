"""Generate high-detail, supersampled anime-inspired rig artwork locally.

The art is authored at 3x resolution and rendered down to the same project-space
dimensions. All assets are deterministic local Pillow artwork; no hosted AI,
subscriptions, or generation credits are used.
"""
from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "assets" / "hero_rig"
ASSETS.mkdir(parents=True, exist_ok=True)
W, H, ART_SCALE = 360, 720, 3
CW, CH = W * ART_SCALE, H * ART_SCALE
SKIN = (226, 174, 145, 255)
SKIN_SHADE = (165, 101, 88, 255)
HAIR = (20, 24, 38, 255)
HAIR_LIGHT = (57, 66, 91, 255)
JACKET = (28, 43, 69, 255)
JACKET_LIGHT = (65, 91, 126, 255)
PANTS = (27, 37, 57, 255)
INK = (24, 25, 37, 255)
WHITE = (244, 239, 229, 255)


class ScaledDraw:
    """Scale Pillow drawing coordinates while keeping the art brief readable."""
    def __init__(self, draw):
        self.draw = draw

    def _xy(self, value):
        if isinstance(value, (list, tuple)) and value and isinstance(value[0], (list, tuple)):
            return [tuple(round(float(v) * ART_SCALE) for v in point) for point in value]
        if isinstance(value, (list, tuple)):
            return tuple(round(float(v) * ART_SCALE) for v in value)
        return value

    def __getattr__(self, name):
        method = getattr(self.draw, name)
        def call(xy, *args, **kwargs):
            xy = self._xy(xy)
            if "width" in kwargs:
                kwargs["width"] = max(1, round(kwargs["width"] * ART_SCALE))
            if "radius" in kwargs:
                kwargs["radius"] = round(kwargs["radius"] * ART_SCALE)
            return method(xy, *args, **kwargs)
        return call


def save_layer(name, painter):
    canvas = Image.new("RGBA", (CW, CH), (0, 0, 0, 0))
    painter(ScaledDraw(ImageDraw.Draw(canvas)))
    bounds = canvas.getbbox()
    if not bounds:
        raise RuntimeError(f"empty rig layer: {name}")
    cropped = canvas.crop(bounds)
    path = ASSETS / f"{name}.png"
    cropped.save(path, optimize=True)
    left, top, right, bottom = bounds
    return {
        "id": name,
        "asset": f"assets/hero_rig/{name}.png",
        "x": (left + right) / (2 * ART_SCALE) - W / 2,
        "y": (top + bottom) / (2 * ART_SCALE) - H / 2,
        "scale": 1,
        "rotation": 0,
        "opacity": 1,
    }


def paint_head(d):
    # Neck and ears sit behind the face silhouette.
    d.rounded_rectangle((158, 213, 203, 278), radius=16, fill=SKIN_SHADE)
    d.ellipse((111, 108, 147, 177), fill=SKIN_SHADE)
    d.ellipse((215, 108, 251, 177), fill=SKIN_SHADE)
    d.ellipse((117, 99, 145, 169), fill=SKIN)
    d.ellipse((219, 99, 247, 169), fill=SKIN)
    d.ellipse((123, 55, 237, 258), fill=SKIN)
    # Soft cheek/jaw shadows and warm highlights.
    d.ellipse((126, 167, 160, 221), fill=(216, 151, 132, 255))
    d.ellipse((202, 167, 234, 221), fill=(216, 151, 132, 255))
    d.ellipse((145, 67, 214, 119), fill=(239, 195, 166, 255))
    d.arc((128, 92, 235, 258), 8, 172, fill=(139, 84, 78, 190), width=2)
    # Layered hair cap, fringe and individual locks.
    d.pieslice((106, 25, 254, 190), 180, 360, fill=HAIR)
    d.polygon([(116, 126),(107, 72),(132, 35),(165, 22),(188, 39),
               (216, 15),(253, 62),(246, 139),(226, 111),(211, 151),
               (192, 111),(177, 155),(158, 111),(140, 145),(132, 105)], fill=HAIR)
    d.polygon([(132, 48),(164, 29),(188, 43),(164, 71)], fill=HAIR_LIGHT)
    d.polygon([(193, 43),(216, 23),(244, 66),(222, 82)], fill=(39, 47, 68, 255))
    d.line([(129, 83),(145, 47),(164, 35)], fill=(83, 94, 119, 230), width=2)
    d.line([(180, 63),(205, 34),(218, 30)], fill=(83, 94, 119, 220), width=2)
    d.line([(220, 81),(239, 67),(246, 91)], fill=(77, 88, 111, 210), width=2)
    d.line([(145, 93),(157, 67),(176, 49)], fill=(47, 55, 78, 255), width=2)
    # Keep a complete neutral face underneath the independently animated eye/mouth overlays.
    # Soft, off-center nose shading avoids a hard vertical facial seam.
    d.arc((173, 169, 188, 184), 205, 285, fill=(161, 103, 91, 105), width=1)
    d.arc((151, 181, 169, 193), 195, 330, fill=(235, 173, 147, 170), width=2)
    d.arc((191, 181, 209, 193), 210, 345, fill=(235, 173, 147, 170), width=2)
        # Ear details and small rim light.
    d.arc((116, 119, 142, 160), 270, 90, fill=(126, 76, 72, 255), width=2)
    d.arc((220, 119, 246, 160), 90, 270, fill=(126, 76, 72, 255), width=2)


def paint_torso(d):
    # Neck/collar and tailored jacket silhouette.
    d.rounded_rectangle((145, 238, 218, 333), radius=20, fill=SKIN_SHADE)
    d.polygon([(108, 300),(146, 277),(215, 277),(258, 306),(283, 500),(78, 500)], fill=JACKET)
    d.polygon([(111, 307),(151, 287),(178, 315),(144, 385),(95, 461)], fill=(38, 59, 91, 255))
    d.polygon([(214, 287),(255, 309),(269, 457),(220, 385),(185, 315)], fill=(21, 34, 57, 255))
    d.polygon([(148, 284),(181, 326),(212, 284),(198, 420),(170, 420)], fill=WHITE)
    d.polygon([(153, 290),(180, 330),(176, 395),(159, 354)], fill=(191, 194, 196, 255))
    d.line([(181, 330),(181, 492)], fill=(106, 133, 164, 255), width=3)
    d.line([(104, 324),(139, 350),(121, 379)], fill=JACKET_LIGHT, width=4)
    d.line([(259, 324),(225, 350),(244, 379)], fill=JACKET_LIGHT, width=4)
    # Seams, folds, stitching and buttons.
    d.line([(113, 390),(129, 430),(118, 477)], fill=(82, 105, 139, 220), width=2)
    d.line([(250, 390),(235, 431),(249, 480)], fill=(9, 19, 36, 220), width=2)
    d.line([(143, 373),(157, 399),(150, 435)], fill=(94, 119, 150, 200), width=2)
    d.line([(219, 375),(205, 405),(215, 437)], fill=(12, 25, 43, 220), width=2)
    d.ellipse((175, 447, 187, 459), fill=(216, 187, 131, 255))
    d.ellipse((178, 450, 184, 456), fill=(91, 76, 62, 255))
    d.line([(91, 485),(143, 476),(169, 486)], fill=(72, 91, 120, 210), width=2)
    d.line([(196, 486),(226, 476),(269, 485)], fill=(10, 20, 37, 210), width=2)


def paint_left_arm(d):
    d.polygon([(107, 315),(77, 330),(47, 480),(73, 495),(128, 370)], fill=JACKET)
    d.polygon([(103, 330),(83, 350),(60, 469),(73, 478),(111, 373)], fill=(48, 68, 101, 255))
    d.line([(89, 366),(75, 421),(68, 462)], fill=JACKET_LIGHT, width=3)
    d.ellipse((48, 474, 82, 514), fill=SKIN)
    d.line([(55, 485),(67, 494),(74, 487)], fill=SKIN_SHADE, width=2)


def paint_right_arm(d):
    d.polygon([(255, 315),(286, 335),(312, 474),(287, 491),(235, 370)], fill=JACKET)
    d.polygon([(261, 330),(282, 353),(300, 468),(286, 478),(249, 373)], fill=(48, 68, 101, 255))
    d.line([(276, 365),(291, 421),(294, 460)], fill=JACKET_LIGHT, width=3)
    d.ellipse((278, 472, 312, 512), fill=SKIN)
    d.line([(285, 485),(296, 495),(304, 487)], fill=SKIN_SHADE, width=2)


def paint_left_leg(d):
    d.polygon([(118, 470),(177, 470),(169, 654),(142, 685),(104, 677)], fill=PANTS)
    d.polygon([(124, 486),(151, 493),(143, 646),(125, 661),(116, 650)], fill=(42, 55, 78, 255))
    d.line([(158, 502),(151, 591),(145, 644)], fill=(82, 98, 122, 220), width=2)
    d.rounded_rectangle((91, 665, 166, 705), radius=15, fill=(220, 226, 232, 255))
    d.polygon([(93, 687),(163, 687),(166, 704),(91, 704)], fill=(133, 150, 171, 255))
    d.line([(105, 679),(151, 679)], fill=WHITE, width=3)


def paint_right_leg(d):
    d.polygon([(188, 470),(245, 470),(258, 654),(287, 680),(268, 696),(216, 682)], fill=PANTS)
    d.polygon([(204, 488),(233, 490),(250, 647),(235, 660),(220, 640)], fill=(42, 55, 78, 255))
    d.line([(199, 507),(211, 590),(226, 644)], fill=(82, 98, 122, 220), width=2)
    d.rounded_rectangle((229, 670, 301, 710), radius=15, fill=(220, 226, 232, 255))
    d.polygon([(230, 690),(299, 690),(301, 709),(229, 709)], fill=(133, 150, 171, 255))
    d.line([(241, 683),(286, 683)], fill=WHITE, width=3)



def paint_eyes_open(d):
    for x in (151, 201):
        d.ellipse((x-9,128,x+10,154),fill=(48,69,91,255))
        d.ellipse((x-5,131,x+6,151),fill=(17,24,37,255))
        d.ellipse((x-3,132,x+2,137),fill=WHITE)
        d.ellipse((x+3,143,x+6,146),fill=(160,198,213,255))
        d.arc((x-12,125,x+13,158),185,350,fill=INK,width=2)
    d.line([(139,125),(153,119),(168,123)],fill=INK,width=4)
    d.line([(193,123),(208,119),(222,125)],fill=INK,width=4)


def paint_eyes_half_closed(d):
    # Upper lids lower over the irises for a distinct half-blink in-between.
    for x in (151, 201):
        d.ellipse((x-9, 135, x+10, 154), fill=(48,69,91,255))
        d.ellipse((x-5, 137, x+6, 152), fill=(17,24,37,255))
        d.rectangle((x-13, 124, x+13, 140), fill=(226,174,145,255))
        d.arc((x-12, 125, x+13, 158), 185, 350, fill=INK, width=3)
    d.line([(139,132),(153,128),(168,130)], fill=INK, width=4)
    d.line([(193,130),(208,128),(222,132)], fill=INK, width=4)


def paint_eyes_blink(d, cover_fraction: float):
    # Draw the open eyes, then progressively lower the upper lid as an in-between.
    paint_eyes_open(d)
    cover_y = 126 + round(29 * cover_fraction)
    for x in (151, 201):
        d.rectangle((x - 14, 126, x + 14, cover_y), fill=SKIN)
        d.line((x - 12, cover_y, x + 12, cover_y), fill=INK, width=3)


def paint_eyes_closed(d):
    d.arc((139,125,170,146),10,170,fill=INK,width=5)
    d.arc((190,125,222,146),10,170,fill=INK,width=5)


def paint_mouth_closed(d):
    d.arc((165,180,197,201),15,165,fill=(117,57,67,255),width=3)


def paint_mouth_open(d):
    d.ellipse((166,178,196,205),fill=(73,29,42,255))
    d.arc((169,181,193,202),5,175,fill=(221,116,127,255),width=3)


def main():
    head = save_layer("head", paint_head)
    eyes = save_layer("eyes_open", paint_eyes_open)
    eyes_closed = save_layer("eyes_closed", paint_eyes_closed)
    eyes_blink_25 = save_layer("eyes_blink_25", lambda d: paint_eyes_blink(d, 0.25))
    eyes_half = save_layer("eyes_half", paint_eyes_half_closed)
    eyes_blink_75 = save_layer("eyes_blink_75", lambda d: paint_eyes_blink(d, 0.75))
    mouth = save_layer("mouth_closed", paint_mouth_closed)
    mouth_open = save_layer("mouth_open", paint_mouth_open)
    eyes["id"] = "eyes"
    eyes["states"] = {
        "open": eyes["asset"],
        "blink_25": eyes_blink_25["asset"],
        "half": eyes_half["asset"],
        "blink_75": eyes_blink_75["asset"],
        "closed": eyes_closed["asset"],
    }
    mouth["id"] = "mouth"
    mouth["states"] = {"closed": mouth["asset"], "open": mouth_open["asset"]}
    parts = [
        head,
        save_layer("torso", paint_torso),
        save_layer("left_arm", paint_left_arm),
        save_layer("right_arm", paint_right_arm),
        save_layer("left_leg", paint_left_leg),
        save_layer("right_leg", paint_right_leg),
        eyes,
        mouth,
    ]
    order = ["left_leg", "right_leg", "torso", "left_arm", "right_arm", "head", "eyes", "mouth"]
    by_id = {part["id"]: part for part in parts}
    ordered = [by_id[name] for name in order]
    print(f"Generated {len(ordered)} supersampled transparent rig layers ({ART_SCALE}x) in {ASSETS}")
    return ordered


if __name__ == "__main__":
    main()
