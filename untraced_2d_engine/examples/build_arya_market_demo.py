from __future__ import annotations
import math, subprocess, sys
from pathlib import Path
from PIL import Image, ImageDraw

W, H, FPS, SECONDS = 720, 1280, 24, 6
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "/tmp/arya-market")
FRAMES = OUT / "frames"
FRAMES.mkdir(parents=True, exist_ok=True)

def poly(d, pts, fill, outline=None, width=1):
    d.polygon([(int(x), int(y)) for x,y in pts], fill=fill, outline=outline, width=width)

def ln(d, pts, fill, width=3):
    d.line([(int(x), int(y)) for x,y in pts], fill=fill, width=width, joint="curve")

def ell(d, box, fill, outline=None, width=1):
    d.ellipse(tuple(map(int, box)), fill=fill, outline=outline, width=width)

def shopper(d, x, foot, s, shirt, pants=(54,53,59,255), phase=0, bag=False):
    skin=(185,132,103,255)
    bob=abs(math.sin(phase))*2*s
    ell(d,(x-10*s,foot-91*s-bob,x+10*s,foot-71*s-bob),skin)
    d.rounded_rectangle((int(x-14*s),int(foot-70*s-bob),int(x+14*s),int(foot-27*s-bob)),radius=max(2,int(5*s)),fill=shirt)
    swing=math.sin(phase)*7*s
    ln(d,[(x-10*s,foot-62*s-bob),(x-17*s-swing,foot-35*s)],skin,max(2,int(5*s)))
    ln(d,[(x+10*s,foot-62*s-bob),(x+17*s+swing,foot-35*s)],skin,max(2,int(5*s)))
    ln(d,[(x-6*s,foot-28*s),(x-9*s+math.sin(phase)*7*s,foot-3*s)],pants,max(2,int(6*s)))
    ln(d,[(x+6*s,foot-28*s),(x+9*s-math.sin(phase)*7*s,foot-3*s)],pants,max(2,int(6*s)))
    if bag:
        bx=x+22*s
        d.rounded_rectangle((int(bx-8*s),int(foot-43*s),int(bx+12*s),int(foot-17*s)),radius=2,fill=(185,91,58,255))
        ln(d,[(bx-4*s,foot-43*s),(bx-2*s,foot-49*s),(bx+6*s,foot-49*s),(bx+9*s,foot-43*s)],(75,54,44,255),max(1,int(2*s)))

def stall(d, x, y, w, h, canopy, sign, kind):
    # Stall facade with a real counter, shaded interior and visible goods
    d.rectangle((x,y+70,x+w,y+h),fill=(94,61,45,255))
    d.rectangle((x+10,y+88,x+w-10,y+h-18),fill=(48,42,38,255))
    poly(d,[(x-12,y+16),(x+w+12,y+16),(x+w,y+88),(x,y+88)],canopy)
    for sx in range(x+8,x+w,38):
        poly(d,[(sx,y+17),(sx+22,y+17),(sx+31,y+87),(sx+9,y+87)],(255,231,197,95))
    d.rectangle((x-3,y+83,x+w+3,y+96),fill=(77,50,38,255))
    # goods grouped on counter shelves
    d.rectangle((x+15,y+h-70,x+w-15,y+h-61),fill=(196,151,104,255))
    colors=[(202,83,61,255),(64,132,117,255),(222,173,75,255),(92,112,160,255)]
    for i in range(max(3,w//35)):
        bx=x+18+i*30
        if bx+18 < x+w-8:
            d.rounded_rectangle((bx,y+h-105-(i%2)*8,bx+19,y+h-72),radius=4,fill=colors[(i+kind)%len(colors)])
    d.rounded_rectangle((x+12,y-20,x+w-12,y+12),radius=5,fill=(58,47,41,255))
    d.text((x+24,y-13),sign,fill=(255,239,211,255))

def market_bg(t):
    im=Image.new("RGB",(W,H),(224,203,169))
    d=ImageDraw.Draw(im,"RGBA")
    # Distant bazaar street converges into a visible vanishing point
    d.rectangle((0,0,W,690),fill=(218,194,158,255))
    poly(d,[(0,0),(250,0),(330,680),(0,760)],(151,112,82,255))
    poly(d,[(720,0),(470,0),(390,680),(720,760)],(161,119,84,255))
    # distant shop fronts and balconies
    for side in ("L","R"):
        for i in range(3):
            if side=="L":
                x=-12+i*72; y=110+i*110; ww=115-i*18
            else:
                x=720-(i+1)*72; y=110+i*110; ww=115-i*18
            d.rectangle((x,y,x+ww,y+175-i*24),fill=(177+i*5,132+i*3,94,255))
            for wx in range(x+14,x+ww-10, thirty:=30):
                d.rectangle((wx,y+28,wx+13,y+65),(247,211,153,190))
    # overhead strings of warm market lights
    ln(d,[(0,70),(360,180),(720,65)],(91,65,48,180),2)
    for i in range(13):
        x=25+i*56; y=85+int(75*math.sin(i/12*math.pi))
        ell(d,(x-4,y-4,x+4,y+4),(255,215,133,255))
    # near stalls, intentionally framing the street rather than filling the whole screen
    stall(d,0,355,225,330,(170,67,53,255),"FRUITS",0)
    stall(d,495,350,225,335,(48,119,108,255),"CLOTHES",1)
    # mid-distance market counter
    stall(d,235,425,250,235,(184,126,55,255),"BAZAAR",2)
    # street floor with perspective paving
    poly(d,[(0,690),(720,690),(720,1280),(0,1280)],(177,145,111,255))
    poly(d,[(0,790),(360,675),(720,790),(720,1280),(0,1280)],(151,119,91,255))
    # cobblestone perspective lines
    for yy in (760,820,900,1000,1120,1240):
        half=80+(yy-700)*.58
        ln(d,[(360-half,yy),(360+half,yy)],(211,180,142,110),2)
    for xx in range(-100,900,105):
        ln(d,[(360+(xx-360)*.16,700),(xx,1280)],(115,88,68,90),2)
    # crowd with depth scaling: small in distance, larger near edges
    people=[
        (325,690,.48,(67,100,130,255),False),(395,700,.5,(150,75,67,255),True),
        (260,760,.64,(80,126,104,255),True),(465,770,.66,(133,91,143,255),False),
        (105,875,.82,(69,105,137,255),True),(610,900,.9,(166,94,61,255),True),
        (245,840,.72,(184,135,64,255),False)]
    for i,(x,y,s,c,b) in enumerate(people):
        shopper(d,x+math.sin(t*1.2+i)*3,y,s,c,phase=t*2+i,bag=b)
    # vendor behind counter
    shopper(d,355,635,.7,(71,111,99,255),phase=t*1.4)
    return im.convert("RGBA")

def arya(im,t):
    d=ImageDraw.Draw(im,"RGBA")
    # Arya walks diagonally toward camera, centered in the open bazaar lane
    phase=2*math.pi*t/1.0
    x=360+math.sin(t*.7)*9
    foot=1125
    stride=math.sin(phase)*32
    bob=abs(math.sin(phase))*5
    # ground contact shadow
    ell(d,(x-74,foot-8,x+74,foot+13),(35,27,23,80))
    # legs connect directly to kurti hem; alternate forward/back foot
    hip_y=foot-255+bob
    for side,sgn in (("left",-1),("right",1)):
        hip=x+sgn*21
        knee=x+sgn*21+sgn*stride*.45
        fx=x+sgn*21+sgn*stride
        ky=foot-125+abs(stride)*.08
        fy=foot-7+max(0,-sgn*stride)*.12
        ln(d,[(hip,hip_y),(knee,ky),(fx,fy)],(48,45,51,255),22)
        ln(d,[(fx-17,fy+2),(fx+23,fy+2)],(245,239,226,255),14)
    # long teal kurti with natural tapered silhouette and hem reaching above knees
    poly(d,[(x-48,foot-670+bob),(x+48,foot-670+bob),(x+66,foot-245+bob),
            (x-66,foot-245+bob)],(48,133,127,255))
    ln(d,[(x-60,foot-270+bob),(x+60,foot-270+bob)],(185,218,193,220),3)
    for yy in (foot-285,foot-300,foot-315):
        ln(d,[(x-58,yy+bob),(x+58,yy+bob)],(167,207,188,180),2)
    # shoulder/neck and scarf
    d.rounded_rectangle((x-15,foot-720+bob,x+15,foot-660+bob),radius=8,fill=(187,133,103,255))
    poly(d,[(x-31,foot-665+bob),(x+15,foot-682+bob),
            (x+82+math.sin(t*3)*7,foot-335+bob),(x+49,foot-315+bob),
            (x+2,foot-580+bob)],(231,169,100,245))
    # arms swing opposite to legs; left hand visible, right carries bag
    swing=math.sin(phase)*19
    skin=(187,133,103,255)
    ln(d,[(x-42,foot-635+bob),(x-66-swing,foot-495+bob),(x-58-swing,foot-410+bob)],skin,18)
    ln(d,[(x+42,foot-635+bob),(x+65+swing,foot-500+bob),(x+72+swing,foot-430+bob)],skin,18)
    # shopping bag hangs from hand, not placed on road
    bx=x+72+swing
    d.rounded_rectangle((int(bx-18),int(foot-438+bob),int(bx+24),int(foot-375+bob)),radius=5,fill=(183,91,58,255),outline=(111,65,47,255),width=2)
    ln(d,[(bx-9,foot-438+bob),(bx-5,foot-454+bob),(bx+12,foot-454+bob),(bx+17,foot-438+bob)],(91,61,45,255),3)
    # face, ears and hair silhouette
    ell(d,(x-52,foot-880+bob,x+52,foot-735+bob),(207,157,126,255))
    ell(d,(x-59,foot-820+bob,x-42,foot-790+bob),skin)
    ell(d,(x+42,foot-820+bob,x+59,foot-790+bob),skin)
    # hair behind face, side locks and crown
    ell(d,(x-58,foot-900+bob,x+58,foot-735+bob),(37,29,34,255))
    d.rectangle((x-57,foot-835+bob,x-34,foot-645+bob),fill=(37,29,34,255))
    d.rectangle((x+34,foot-835+bob,x+57,foot-645+bob),fill=(37,29,34,255))
    ell(d,(x-48,foot-875+bob,x+48,foot-735+bob),(207,157,126,255))
    d.pieslice((x-58,foot-907+bob,x+58,foot-765+bob),180,360,fill=(37,29,34,255))
    poly(d,[(x-51,foot-830+bob),(x-40,foot-885+bob),(x-10,foot-905+bob),
            (x+22,foot-889+bob),(x+53,foot-835+bob),(x+25,foot-846+bob),
            (x+3,foot-864+bob),(x-19,foot-842+bob)],(37,29,34,255))
    # eyes blink; facial details stay aligned
    blink=(t%2.8)<.13
    for ex in (x-19,x+19):
        if blink: ln(d,[(ex-6,foot-815+bob),(ex+6,foot-815+bob)],(54,39,39,255),3)
        else: ell(d,(ex-4,foot-822+bob,ex+4,foot-806+bob),(42,37,39,255))
    ln(d,[(x-26,foot-834+bob),(x-12,foot-836+bob)],(61,43,40,255),2)
    ln(d,[(x+12,foot-836+bob),(x+26,foot-834+bob)],(61,43,40,255),2)
    ln(d,[(x,foot-805+bob),(x-2,foot-791+bob)],(151,96,78,255),2)
    d.arc((x-12,foot-790+bob,x+12,foot-772+bob),8,165,fill=(126,62,65,255),width=3)
    ell(d,(x-54,foot-800+bob,x-47,foot-790+bob),(231,188,105,255))
    ell(d,(x+47,foot-800+bob,x+54,foot-790+bob),(231,188,105,255))
    # subtle hair strand motion
    ln(d,[(x+42,foot-865+bob),(x+65+math.sin(t*4)*5,foot-820+bob),
          (x+67+math.sin(t*4)*7,foot-775+bob)],(57,43,48,255),4)

def main():
    for frame in range(FPS*SECONDS):
        t=frame/FPS
        im=market_bg(t)
        arya(im,t)
        im.convert("RGB").save(FRAMES/f"frame_{frame:06d}.jpg",quality=94)
    mp4=OUT/"arya-market-demo.mp4"
    subprocess.run(["ffmpeg","-hide_banner","-loglevel","error","-y","-framerate",str(FPS),
                    "-i",str(FRAMES/"frame_%06d.jpg"),"-c:v","libx264","-preset","medium",
                    "-crf","18","-pix_fmt","yuv420p","-movflags","+faststart",str(mp4)],check=True)
    subprocess.run(["ffprobe","-v","error","-show_entries","format=duration","-of","csv=p=0",str(mp4)],check=True)
    print(f"Created {mp4} ({mp4.stat().st_size} bytes)")
if __name__=="__main__": main()
