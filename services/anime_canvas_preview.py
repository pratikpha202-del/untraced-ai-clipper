"""Embedded HTML5 Canvas motion preview for the UNTRACED Anime Scene Studio.

This is a browser-side preview only. Final exports continue through the owned
Python 2D renderer and its validated MP4 pipeline.
"""
from __future__ import annotations

def anime_canvas_preview_html() -> str:
    """Return a self-contained, responsive mall-scene Canvas preview."""
    return r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
*{box-sizing:border-box}body{margin:0;background:#0b1220;color:#e5e7eb;font-family:Inter,system-ui,sans-serif}
.shell{max-width:900px;margin:auto;padding:12px;background:linear-gradient(145deg,#111c31,#0c1424);border:1px solid #26354d;border-radius:18px}
.top{display:flex;justify-content:space-between;align-items:center;gap:10px;padding:4px 4px 12px;flex-wrap:wrap}
.tag{font-size:11px;letter-spacing:1.5px;color:#9fb4d0;text-transform:uppercase}
.controls{display:flex;align-items:center;gap:10px}
button{border:1px solid #526783;background:#1c2b43;color:#f8fafc;padding:8px 14px;border-radius:10px;font-weight:650}
input{accent-color:#d9b77a;width:100px}
.stage{position:relative;width:100%;aspect-ratio:9/16;max-height:760px;overflow:hidden;border-radius:12px;background:#1b2638}
canvas{width:100%;height:100%;display:block}
.note{font-size:11px;color:#91a2ba;padding:10px 4px 2px}
</style>
</head>
<body>
<div class="shell">
 <div class="top"><div><div class="tag">UNTRACED · Anime Scene Preview</div><strong>Ayan &amp; Naziya — Mall Walk</strong></div>
 <div class="controls"><label class="tag" for="speed">Speed</label><input id="speed" type="range" min=".5" max="1.6" step=".1" value="1"><button id="toggle">Pause</button></div></div>
 <div class="stage"><canvas id="scene" width="540" height="960" aria-label="Animated anime-style mall scene preview"></canvas></div>
 <div class="note">Live Canvas preview · motion loop only · final MP4 is rendered by the UNTRACED 2D engine.</div>
</div>
<script>
(()=>{
const c=document.getElementById('scene'),x=c.getContext('2d'),W=540,H=960;
let t=0,last=0,running=true,speed=1;
const $=id=>document.getElementById(id);
$('toggle').onclick=()=>{running=!running;$('toggle').textContent=running?'Pause':'Play';};
$('speed').oninput=e=>speed=Number(e.target.value);
function rounded(a,b,w,h,r,fill,stroke){x.beginPath();x.roundRect(a,b,w,h,r);x.fillStyle=fill;x.fill();if(stroke){x.strokeStyle=stroke;x.lineWidth=2;x.stroke();}}
function background(){
 const g=x.createLinearGradient(0,0,0,H);g.addColorStop(0,'#19263b');g.addColorStop(.62,'#34445b');g.addColorStop(1,'#77808d');x.fillStyle=g;x.fillRect(0,0,W,H);
 x.fillStyle='#111b2d';x.fillRect(0,0,W,190);
 for(let i=-2;i<9;i++){x.fillStyle='rgba(135,166,196,.25)';x.beginPath();x.moveTo(i*100,0);x.lineTo(i*100+36,0);x.lineTo(i*100+130,190);x.lineTo(i*100+95,190);x.fill();}
 x.fillStyle='#9aaec2';x.fillRect(0,188,W,5);
 x.fillStyle='#26364d';x.fillRect(0,195,W,100);x.fillStyle='#91a8bd';x.fillRect(0,286,W,7);
 for(let i=0;i<12;i++){x.strokeStyle='rgba(174,199,220,.35)';x.beginPath();x.moveTo(i*52,198);x.lineTo(i*52,286);x.stroke();}
 // store windows
 rounded(18,320,190,290,10,'#111b2a','#b7c8d8');rounded(24,330,178,270,4,'#633c57');
 rounded(332,320,190,290,10,'#111b2a','#b7c8d8');rounded(338,330,178,270,4,'#315a70');
 rounded(48,308,130,35,8,'#e5c58f');rounded(362,308,130,35,8,'#e5c58f');
 x.fillStyle='#3a2e2a';x.font='10px sans-serif';x.fillText('FASHION',82,330);x.fillText('STYLE',406,330);
 // mannequin and dress
 x.fillStyle='#e8c7a6';x.beginPath();x.arc(110,405,20,0,Math.PI*2);x.fill();x.fillStyle='#d6d6d0';x.fillRect(104,425,12,38);
 x.fillStyle='#b64e7a';x.beginPath();x.moveTo(94,455);x.lineTo(126,455);x.lineTo(150,555);x.lineTo(70,555);x.closePath();x.fill();
 x.strokeStyle='#f3c7d4';x.lineWidth=3;x.beginPath();x.moveTo(108,462);x.lineTo(84,542);x.moveTo(112,462);x.lineTo(136,542);x.stroke();
 // floor and perspective
 x.fillStyle='#697483';x.fillRect(0,615,W,345);
 x.strokeStyle='rgba(225,232,239,.45)';x.lineWidth=1.4;
 for(let y of [660,710,775,855,950]){x.beginPath();x.moveTo(0,y);x.lineTo(W,y);x.stroke();}
 for(let i=-5;i<=5;i++){x.beginPath();x.moveTo(270,610);x.lineTo(270+i*120,960);x.stroke();}
 // subtle moving display lights
 for(let i=0;i<3;i++){x.fillStyle='rgba(255,211,151,.18)';x.beginPath();x.ellipse(75+i*195,645,42,13,0,0,Math.PI*2);x.fill();}
}
function limb(x1,y1,x2,y2,width,color){x.strokeStyle=color;x.lineWidth=width;x.lineCap='round';x.beginPath();x.moveTo(x1,y1);x.lineTo(x2,y2);x.stroke();}
function character(cx,cy,kind,phase,turn){
 const female=kind==='naziya',walk=Math.sin(phase)*.65,arm=Math.sin(phase+Math.PI)*.55;
 x.save();x.translate(cx,cy);x.rotate(turn);
 // soft ground shadow
 x.fillStyle='rgba(8,14,25,.24)';x.beginPath();x.ellipse(0,5,42,9,0,0,Math.PI*2);x.fill();
 const skin=female?'#c98f6c':'#bd805f',hair=female?'#251b20':'#211a1b';
 // legs behind torso
 limb(-12,-76,-15+walk*17,-20,13,female?'#e8d8c8':'#303b50');
 limb(12,-76,15-walk*17,-20,13,female?'#e8d8c8':'#303b50');
 // shoes
 rounded(-29+walk*17,-24,25,10,5,'#f1f4f7');rounded(4-walk*17,-24,25,10,5,'#f1f4f7');
 // torso silhouette and outfit
 if(female){rounded(-24,-142,48,70,13,'#287d7b');x.fillStyle='#e6d7c5';x.fillRect(-4,-140,8,65);x.fillStyle='#b75d70';x.beginPath();x.moveTo(-20,-130);x.quadraticCurveTo(-40,-100,-24,-70);x.lineTo(-12,-80);x.lineTo(-12,-130);x.fill();}
 else{rounded(-25,-143,50,72,12,'#263d5d');rounded(-17,-142,34,9,4,'#e7e4db');}
 // arms, shoulder to hand
 limb(-21,-132,-31+arm*13,-91,11,female?'#287d7b':'#263d5d');limb(-31+arm*13,-91,-22+arm*17,-77,9,skin);
 limb(21,-132,31-arm*13,-91,11,female?'#287d7b':'#263d5d');limb(31-arm*13,-91,22-arm*17,-77,9,skin);
 // neck
 rounded(-8,-158,16,20,5,skin);
 // hair back + head
 if(female){x.fillStyle=hair;x.beginPath();x.ellipse(0,-183,29,38,0,0,Math.PI*2);x.fill();x.fillRect(-27,-190,12,67);x.fillRect(15,-190,12,67);}
 x.fillStyle=skin;x.beginPath();x.ellipse(0,-183,24,31,0,0,Math.PI*2);x.fill();
 x.fillStyle=hair;x.beginPath();x.ellipse(0,-203,27,17,0,Math.PI,Math.PI*2);x.fill();
 if(female){x.beginPath();x.moveTo(-24,-203);x.quadraticCurveTo(-4,-222,25,-202);x.lineTo(15,-194);x.quadraticCurveTo(0,-205,-10,-194);x.fill();}
 else{x.beginPath();x.moveTo(-25,-200);x.quadraticCurveTo(-20,-229,5,-224);x.quadraticCurveTo(28,-224,25,-197);x.quadraticCurveTo(5,-210,-8,-198);x.fill();}
 // eyes and smile
 x.fillStyle='#fff';x.beginPath();x.ellipse(-9,-184,5,7,0,0,Math.PI*2);x.ellipse(9,-184,5,7,0,0,Math.PI*2);x.fill();
 x.fillStyle='#273b50';x.beginPath();x.arc(-8,-183,2.5,0,Math.PI*2);x.arc(10,-183,2.5,0,Math.PI*2);x.fill();
 x.strokeStyle='#713f43';x.lineWidth=2;x.beginPath();x.arc(0,-173,7,.15,Math.PI-.15);x.stroke();
 x.restore();
}
function draw(){
 x.clearRect(0,0,W,H);background();
 const walk=Math.min(1,Math.max(0,t/2.8));
 const stop=Math.max(0,(t-2.8)/1.8);
 const sway=Math.sin(t*1.8)*.025;
 const travel=walk*26;
 // gentle camera drift / push-in
 x.save();x.translate(270,480);x.scale(1+Math.min(t/8,.04),1+Math.min(t/8,.04));x.translate(-270,-480);
 character(222+travel,690,'ayan',t*5, t>3?-.025:0);
 character(320+travel,690,'naziya',t*5+Math.PI, t>3?.035:0);
 // camera sparkle accents
 x.restore();
}
function frame(ms){if(!last)last=ms;const dt=Math.min(.05,(ms-last)/1000);last=ms;if(running){t+=dt*speed;if(t>8)t=0;}draw();requestAnimationFrame(frame);}
draw();requestAnimationFrame(frame);
})();
</script>
</body>
</html>"""


def render_anime_canvas_preview(height: int = 820) -> None:
    """Render the browser-side animated preview in the Studio page."""
    import streamlit.components.v1 as components

    components.html(anime_canvas_preview_html(), height=height, scrolling=False)
