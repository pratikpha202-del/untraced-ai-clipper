"""Generate separable cinematic background plates for the living-scene demo."""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter
import math

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "assets" / "living_city"
OUT.mkdir(parents=True, exist_ok=True)
W, H = 1080, 1920


def save(name, image):
    path = OUT / f"{name}.png"
    image.save(path, optimize=True)
    return f"assets/living_city/{name}.png"


def main():
    sky = Image.new("RGBA", (W, H))
    pixels = sky.load()
    for y in range(H):
        t = y / H
        color = (int(7+8*t), int(15+16*t), int(34+27*t), 255)
        for x in range(W): pixels[x, y] = color
    sky_path = save("sky", sky)

    city = Image.new("RGBA", (W, H), (0,0,0,0)); d = ImageDraw.Draw(city)
    blocks = [(20,330,170),(205,210,250),(445,310,200),(700,250,300),(900,160,225)]
    for i,(x,width,height) in enumerate(blocks):
        top=H-650-height
        d.rectangle((x,top,x+width,H-650),fill=(7,12,26,242))
        for wy in range(top+35,H-675,58):
            for wx in range(x+20,x+width-12,34):
                if (wx//3+wy//5+i)%4:
                    d.rounded_rectangle((wx,wy,wx+9,wy+20),radius=3,fill=(104,166,203,130))
    city_path=save("city",city)

    road=Image.new("RGBA",(W,H),(0,0,0,0)); d=ImageDraw.Draw(road)
    d.rectangle((0,1260,W,H),fill=(5,9,19,245))
    for i in range(52):
        x=(i*97)%W; y=1300+(i*71)%570
        d.line((x,y,x+18+(i%7)*13,y+3),fill=(90,146,185,55+(i%4)*12),width=2+(i%3))
    road_path=save("wet_road",road)

    lamp=Image.new("RGBA",(W,H),(0,0,0,0)); d=ImageDraw.Draw(lamp)
    d.line((820,80,820,980),fill=(24,31,45,255),width=18)
    d.line((820,300,735,300),fill=(24,31,45,255),width=14)
    d.ellipse((690,280,765,340),fill=(255,198,130,255))
    lamp_path=save("streetlamp",lamp)
    print({"background_layers":[sky_path,city_path,road_path,lamp_path]})

if __name__ == "__main__": main()
