from __future__ import annotations
import math, subprocess, sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter

W, H, FPS, SECONDS = 720, 1280, 24, 6
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "/tmp/arya-market")
FRAMES = OUT / "frames"
FRAMES.mkdir(parents=True, exist_ok=True)

def ellipse(d, box, fill, outline=None, width=1):
    d.ellipse(tuple(map(int, box)), fill=fill, outline=outline, width=width)

def line(d, pts, fill, width=3):
    d.line([(int(x), int(y)) for x,y in pts], fill=fill, width=width, joint="curve")

def market_bg(t):
    im = Image.new("RGB", (W,H), (239,220,190))
    d = ImageDraw.Draw(im, "RGBA")
    # warm late-afternoon sky and distant buildings
    d.rectangle((0,0,W,530), fill=(225,203,169,255))
    for x,ww,hh,c in [(0,150,360,(169,126,92,255)),(145,165,420,(188,143,101,255)),
                      (500,220,390,(177,133,98,255))]:
        d.rectangle((x,530-hh,x+ww,530), fill=c)
        for wx in range(x+18,x+ww-10,38):
            for wy in range(180,510,55):
                d.rectangle((wx,wy,wx+14,wy+23), fill=(255,218,151,150))
    # shop fronts / awnings
    for x, color in [(0,(165,63,49,255)),(240,(49,111,105,255)),(480,(181,111,42,255))]:
        d.rectangle((x,360,x+230,690), fill=(102,69,49,255))
        d.rectangle((x-8,330,x+238,415), fill=color)
        for sx in range(x+12,x+230,42):
            d.polygon([(sx,330),(sx+24,330),(sx+36,415),(sx+12,415)], fill=(255,240,213,95))
        d.rectangle((x+20,445,x+210,650), fill=(49,42,37,255))
        # shelves / merchandise
        for sy in (490,555,620):
            d.rectangle((x+25,sy,x+205,sy+7), fill=(205,164,116,255))
            for j in range(6):
                bx=x+35+j*27
                d.rounded_rectangle((bx,sy-30,bx+18,sy), radius=4,
                                    fill=[(194,83,64,255),(73,131,118,255),(222,174,74,255)][j%3])
    # shop signboards
    for x, label in [(30,"FRESH"),(270,"BAZAAR"),(510,"STYLE")]:
        d.rounded_rectangle((x,270,x+175,318), radius=8, fill=(54,49,43,245))
        d.text((x+20,282), label, fill=(255,239,204,255), stroke_width=0)
    # pavement and road
    d.rectangle((0,690,W,H), fill=(190,157,119,255))
    d.polygon([(0,890),(720,820),(720,1280),(0,1280)], fill=(112,104,94,255))
    line(d,[(0,892),(720,824)],(232,207,166,255),7)
    for i in range(14):
        x=(i*83)%W
        y=940+(i%4)*78
        d.line((x,y,x+45,y-4), fill=(207,195,174,100), width=3)
    # crowd silhouettes at different depths, subtly shifting
    for idx,(bx,by,scale,shirt) in enumerate([
        (70,760,.72,(67,95,117,255)),(210,735,.62,(143,77,64,255)),
        (505,755,.78,(66,113,92,255)),(635,720,.58,(122,91,133,255)),
        (390,810,.52,(179,124,59,255))]):
        x=bx+math.sin(t*1.3+idx)*8
        draw_person(d,x,by,scale,shirt,phase=t*2+idx)
    # foreground shopping bags and stalls create depth
    d.rounded_rectangle((24,805,92,895), radius=8, fill=(188,89,58,255))
    line(d,[(38,805),(43,780),(72,780),(80,805)],(75,54,43,255),4)
    d.rounded_rectangle((610,850,690,950), radius=8, fill=(225,181,91,255))
    line(d,[(625,850),(630,822),(670,822),(676,850)],(75,54,43,255),4)
    return im.convert("RGBA")

def draw_person(d,x,y,s,shirt,phase=0):
    # background shoppers: head, torso, legs, tiny arm swing
    skin=(183,126,94,255)
    ellipse(d,(x-12*s,y-85*s,x+12*s,y-61*s),skin)
    d.rounded_rectangle((int(x-19*s),int(y-60*s),int(x+19*s),int(y-8*s)),
                        radius=max(2,int(7*s)), fill=shirt)
    swing=math.sin(phase)*8*s
    line(d,[(x-13*s,y-50*s),(x-22*s+swing,y-20*s)],shirt,max(2,int(7*s)))
    line(d,[(x+13*s,y-50*s),(x+22*s-swing,y-20*s)],shirt,max(2,int(7*s)))
    line(d,[(x-8*s,y-8*s),(x-12*s+math.sin(phase)*5*s,y+35*s)],(49,48,48,255),max(3,int(8*s)))
    line(d,[(x+8*s,y-8*s),(x+12*s-math.sin(phase)*5*s,y+35*s)],(49,48,48,255),max(3,int(8*s)))

def draw_arya(im,t):
    d=ImageDraw.Draw(im,"RGBA")
    # walking cycle: 1.15s per step; advance across market
    phase=2*math.pi*t/1.15
    x=345 + 25*t
    ground=1110
    bob=abs(math.sin(phase))*7
    # soft contact shadow
    ellipse(d,(x-90,ground-8,x+90,ground+18),(28,24,22,75))
    # legs, alternating stride
    stride=math.sin(phase)*27
    for side,off in [("left",-1),("right",1)]:
        hip=x+off*22
        knee_x=hip+off*stride*.45
        foot_x=hip+off*stride
        knee_y=ground-120+abs(stride)*.18
        foot_y=ground-12+max(0,-off*stride)*.18
        line(d,[(hip,ground-270+bob),(knee_x,knee_y),(foot_x,foot_y)],(52,49,55,255),24)
        line(d,[(foot_x-15,foot_y+3),(foot_x+28,foot_y+3)],(244,238,225,255),16)
        line(d,[(foot_x-10,foot_y-3),(foot_x+20,foot_y-3)],(130,128,125,255),3)
    # body / kurti, modest casual pastel teal outfit
    d.polygon([(x-53,ground-700+bob),(x+53,ground-700+bob),
               (x+72,ground-370+bob),(x-72,ground-370+bob)], fill=(54,139,132,255))
    d.polygon([(x-52,ground-690+bob),(x+52,ground-690+bob),
               (x+65,ground-390+bob),(x-65,ground-390+bob)], outline=(36,98,96,255))
    # kurti hem pattern
    for yy in range(int(ground-430),int(ground-390),13):
        line(d,[(x-60,yy+bob),(x+60,yy+bob)],(171,218,197,190),2)
    # scarf flowing lightly
    d.polygon([(x-37,ground-680+bob),(x+8,ground-700+bob),
               (x+75+math.sin(t*3)*8,ground-430+bob),
               (x+40,ground-405+bob),(x+5,ground-600+bob)], fill=(238,178,104,235))
    # arms swing naturally
    arm=math.sin(phase)*20
    line(d,[(x-48,ground-665+bob),(x-72-arm,ground-520+bob),(x-65-arm,ground-440+bob)],
         (183,126,94,255),20)
    line(d,[(x+48,ground-665+bob),(x+70+arm,ground-530+bob),(x+65+arm,ground-455+bob)],
         (183,126,94,255),20)
    # shopping bag in right hand
    bagx=x+70+arm
    d.rounded_rectangle((int(bagx-20),int(ground-450+bob),int(bagx+25),int(ground-390+bob)),
                        radius=5, fill=(198,113,67,255), outline=(112,70,48,255), width=2)
    line(d,[(bagx-10,ground-450+bob),(bagx-5,ground-468+bob),(bagx+12,ground-468+bob),(bagx+17,ground-450+bob)],
         (95,64,49,255),3)
    # neck and face
    d.rounded_rectangle((x-17,ground-755+bob,x+17,ground-690+bob),radius=10,fill=(183,126,94,255))
    ellipse(d,(x-55,ground-870+bob,x+55,ground-730+bob),(204,151,119,255))
    ellipse(d,(x-64,ground-825+bob,x-40,ground-785+bob),(183,126,94,255))
    ellipse(d,(x+40,ground-825+bob,x+64,ground-785+bob),(183,126,94,255))
    # long dark hair, back silhouette + swaying strands
    d.ellipse((x-62,ground-892+bob,x+62,ground-735+bob),(38,30,34,255))
    d.rectangle((x-60,ground-830+bob,x-31,ground-650+bob),fill=(38,30,34,255))
    d.rectangle((x+31,ground-830+bob,x+60,ground-650+bob),fill=(38,30,34,255))
    ellipse(d,(x-53,ground-875+bob,x+53,ground-735+bob),(204,151,119,255))
    d.pieslice((x-58,ground-895+bob,x+58,ground-760+bob),180,360,fill=(38,30,34,255))
    d.polygon([(x-53,ground-820+bob),(x-42,ground-885+bob),(x-10,ground-900+bob),
               (x+24,ground-884+bob),(x+55,ground-835+bob),(x+25,ground-840+bob),
               (x+4,ground-858+bob),(x-20,ground-835+bob)],fill=(38,30,34,255))
    # eyes, brows, nose, smile; blink every ~3 seconds
    blink=(t%3.1)<.14
    for ex in (x-22,x+22):
        if blink:
            line(d,[(ex-8,ground-813+bob),(ex+8,ground-813+bob)],(50,37,36,255),3)
        else:
            ellipse(d,(ex-5,ground-819+bob,ex+5,ground-804+bob),(40,37,42,255))
    line(d,[(x-29,ground-828+bob),(x-14,ground-831+bob)],(58,39,37,255),3)
    line(d,[(x+14,ground-831+bob),(x+29,ground-828+bob)],(58,39,37,255),3)
    line(d,[(x,ground-806+bob),(x-3,ground-790+bob)],(151,97,79,255),2)
    d.arc((x-13,ground-789+bob,x+13,ground-770+bob),10,165,fill=(128,62,66,255),width=3)
    # tiny earrings
    ellipse(d,(x-57,ground-796+bob,x-49,ground-785+bob),(232,190,105,255))
    ellipse(d,(x+49,ground-796+bob,x+57,ground-785+bob),(232,190,105,255))
    # hair flyaway motion
    line(d,[(x+42,ground-865+bob),(x+70+math.sin(t*4)*6,ground-825+bob),
            (x+72+math.sin(t*4)*9,ground-780+bob)],(55,43,47,255),5)

def main():
    for frame in range(FPS*SECONDS):
        t=frame/FPS
        im=market_bg(t)
        draw_arya(im,t)
        # foreground light haze and subtle cinematic vignette
        im=im.convert("RGB")
        im.save(FRAMES/f"frame_{frame:06d}.jpg",quality=92)
    mp4=OUT/"arya-market-demo.mp4"
    subprocess.run(["ffmpeg","-hide_banner","-loglevel","error","-y","-framerate",str(FPS),
                    "-i",str(FRAMES/"frame_%06d.jpg"),"-c:v","libx264","-preset","medium",
                    "-crf","19","-pix_fmt","yuv420p","-movflags","+faststart",str(mp4)],check=True)
    subprocess.run(["ffprobe","-v","error","-show_entries","format=duration","-of","csv=p=0",str(mp4)],check=True)
    print(f"Created {mp4} ({mp4.stat().st_size} bytes)")
if __name__=="__main__": main()
