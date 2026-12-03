"""Generate original, reusable demo artwork with Pillow; no AI services or credits."""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter
import math

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "assets"
ASSETS.mkdir(parents=True, exist_ok=True)


def background() -> None:
    w, h = 540, 960
    im = Image.new("RGB", (w, h)); px = im.load()
    for y in range(h):
        t = y / h
        color = (int(12 + 13*t), int(22 + 18*t), int(43 + 28*t))
        for x in range(w): px[x, y] = color
    d = ImageDraw.Draw(im, "RGBA")
    # Distant city blocks and softly glowing windows.
    for i, (x, bw, bh) in enumerate([(8,76,300),(92,58,390),(160,90,330),(270,68,430),(348,76,350),(440,90,410)]):
        top = h-bh
        d.rectangle((x, top, x+bw, h), fill=(8,13,28,235))
        for wy in range(top+24, h-40, 42):
            for wx in range(x+12, x+bw-8, 22):
                if (wx+wy+i*9) % 3:
                    d.rectangle((wx,wy,wx+5,wy+12), fill=(95,150,190,95))
    # Warm street lamp glow.
    glow = Image.new("RGBA", (w,h)); gd=ImageDraw.Draw(glow)
    gd.ellipse((330,250,570,500), fill=(245,165,92,45)); glow=glow.filter(ImageFilter.GaussianBlur(65))
    im=Image.alpha_composite(im.convert("RGBA"),glow); d=ImageDraw.Draw(im,"RGBA")
    d.line((454,0,454,430), fill=(35,43,58,255), width=8)
    d.ellipse((422,390,486,448), fill=(255,191,112,245))
    d.rectangle((0,690,w,h), fill=(7,12,24,255))
    # Wet road reflections.
    for i in range(26):
        x=(i*71)%w; y=720+(i*37)%220
        d.line((x,y,x+18+(i%5)*8,y+2), fill=(100,153,185,55), width=2+(i%3))
    # Rain streaks.
    for i in range(130):
        x=(i*47+13)%w; y=(i*83)%h
        d.line((x,y,x-7,y+22), fill=(150,190,220,65), width=1)
    im.convert("RGB").save(ASSETS/"rainy_city_night.png", quality=94)


def character(expression: str) -> None:
    w,h=360,720
    im=Image.new("RGBA",(w,h),(0,0,0,0)); d=ImageDraw.Draw(im)
    # Shadow, legs and sneakers.
    d.ellipse((55,675,305,710), fill=(0,0,0,90))
    d.polygon([(118,470),(177,470),(169,654),(142,685),(104,677)], fill=(28,38,59,255))
    d.polygon([(188,470),(245,470),(258,654),(287,680),(268,696),(216,682)], fill=(24,34,54,255))
    d.rounded_rectangle((91,665,166,705), radius=15, fill=(218,225,230,255))
    d.rounded_rectangle((229,670,301,710), radius=15, fill=(218,225,230,255))
    # Neck and jacket torso.
    d.rounded_rectangle((145,245,220,335), radius=24, fill=(191,128,99,255))
    d.polygon([(108,300),(150,278),(213,278),(258,306),(283,500),(78,500)], fill=(26,42,69,255))
    d.polygon([(150,285),(182,330),(211,285),(198,420),(170,420)], fill=(225,224,216,255))
    d.line((182,333,182,492), fill=(95,120,148,255), width=5)
    # Arms and hands.
    d.polygon([(107,315),(76,330),(47,480),(73,495),(128,370)], fill=(26,42,69,255))
    d.polygon([(255,315),(286,335),(312,474),(287,491),(235,370)], fill=(26,42,69,255))
    d.ellipse((48,474,82,514), fill=(191,128,99,255)); d.ellipse((278,472,312,512), fill=(191,128,99,255))
    # Face, ears and hair.
    d.ellipse((112,86,151,150), fill=(184,119,91,255)); d.ellipse((211,86,250,150), fill=(184,119,91,255))
    d.ellipse((126,58,236,250), fill=(205,151,119,255))
    d.pieslice((113,32,249,205), 180, 360, fill=(22,25,36,255))
    d.polygon([(119,112),(111,59),(145,26),(180,42),(210,18),(251,67),(240,133),(219,98),(194,124),(180,82),(153,125),(137,93)], fill=(19,23,34,255))
    # Eyes and brows vary by expression.
    if expression == "blink":
        d.arc((143,139,169,158), 10, 170, fill=(35,31,34,255), width=5)
        d.arc((191,139,217,158), 10, 170, fill=(35,31,34,255), width=5)
        d.arc((164,184,198,205), 10, 165, fill=(106,51,57,255), width=4)
    elif expression == "sad":
        d.line((143,142,164,149), fill=(48,38,37,255), width=5); d.line((194,149,216,142), fill=(48,38,37,255), width=5)
        d.ellipse((149,151,166,165), fill=(29,37,49,255)); d.ellipse((195,151,212,165), fill=(29,37,49,255))
        d.arc((164,184,198,218), 205, 335, fill=(106,51,57,255), width=4)
        d.ellipse((207,164,213,184), fill=(120,190,220,180))
    elif expression == "surprised":
        d.ellipse((146,139,166,168), fill=(25,34,48,255)); d.ellipse((194,139,214,168), fill=(25,34,48,255))
        d.ellipse((166,184,196,218), fill=(70,36,43,255))
    else:
        d.line((143,143,165,139), fill=(48,38,37,255), width=4); d.line((194,139,216,143), fill=(48,38,37,255), width=4)
        d.ellipse((147,148,165,165), fill=(25,34,48,255)); d.ellipse((195,148,213,165), fill=(25,34,48,255))
        d.arc((164,177,198,205), 10, 165, fill=(106,51,57,255), width=4)
    # Jacket seams and collar details.
    d.line((105,322,139,350,121,379), fill=(100,129,157,255), width=5)
    d.line((259,322,225,350,244,379), fill=(100,129,157,255), width=5)
    d.ellipse((175,445,187,457), fill=(205,181,132,255))
    im.save(ASSETS/f"character_{expression}.png")


def main() -> None:
    background()
    for mood in ("neutral","sad","surprised","blink"):
        character(mood)
    print(f"Generated reusable demo artwork in {ASSETS}")

if __name__ == "__main__": main()
