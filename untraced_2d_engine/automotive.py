"""Lightweight automobile engineering models and procedural 2D vehicle rigs."""
from __future__ import annotations
import math
from pathlib import Path
from typing import Any
from PIL import Image, ImageDraw

VEHICLE_SPECS={
 "motorcycle":{"wheel_radius_m":0.31,"wheelbase_m":1.36,"mass_kg":180,"body_color":(44,78,112),"speed_mps":8.0},
 "car":{"wheel_radius_m":0.32,"wheelbase_m":2.65,"mass_kg":1450,"body_color":(53,92,132),"speed_mps":12.0},
 "bus":{"wheel_radius_m":0.48,"wheelbase_m":5.2,"mass_kg":9200,"body_color":(190,145,54),"speed_mps":8.0},
 "truck":{"wheel_radius_m":0.46,"wheelbase_m":4.1,"mass_kg":6500,"body_color":(92,105,112),"speed_mps":9.0},
}
def detect_vehicle_type(description: str) -> str|None:
 text=(description or "").lower()
 if any(x in text for x in ("motorcycle","motorbike","bike","दुचाकी","बाईक")): return "motorcycle"
 if any(x in text for x in ("bus","बस")): return "bus"
 if any(x in text for x in ("truck","lorry","ट्रक")): return "truck"
 if any(x in text for x in ("car","sedan","hatchback","suv","कार","गाडी")): return "car"
 return None

def vehicle_dynamics(kind: str, speed_mps: float, steering_degrees: float=0.0,
                     road_bump_m: float=0.0, wetness: float=0.0) -> dict[str, float]:
 if kind not in VEHICLE_SPECS: raise ValueError("unsupported vehicle type")
 spec=VEHICLE_SPECS[kind]; speed=max(0.0,float(speed_mps))
 radius=spec["wheel_radius_m"]
 wheel_angular_velocity=speed/radius
 yaw_rate=speed*math.tan(math.radians(max(-35,min(35,float(steering_degrees)))))/max(0.5,spec["wheelbase_m"])
 bump=max(-0.2,min(0.2,float(road_bump_m)))
 wet=max(0.0,min(1.0,float(wetness)))
 return {"wheel_angular_velocity_rad_s":round(wheel_angular_velocity,4),
  "wheel_rotation_degrees_per_second":round(math.degrees(wheel_angular_velocity),3),
  "yaw_rate_rad_s":round(yaw_rate,5),"suspension_displacement_m":round(bump*0.72,4),
  "tire_grip_factor":round(1.0-0.38*wet,3),"water_spray_factor":round(min(1,wet*speed/18),3)}

def build_vehicle_rig(root: Path, vehicle_id: str, kind: str) -> list[dict[str,Any]]:
 if kind not in VEHICLE_SPECS: raise ValueError("unsupported vehicle type")
 root=Path(root); folder=Path("image_less")/("vehicle_"+vehicle_id.replace("/","_"))
 out=root/folder; out.mkdir(parents=True,exist_ok=True); spec=VEHICLE_SPECS[kind]
 def save(name,size,draw):
  im=Image.new("RGBA",size,(0,0,0,0)); draw(ImageDraw.Draw(im)); im.save(out/f"{name}.png")
  return (folder/f"{name}.png").as_posix()
 body_color=spec["body_color"]
 if kind=="motorcycle":
  body=save("body",(310,170),lambda d:(d.line((70,118,155,76,225,113),fill=(*body_color,255),width=13),d.ellipse((125,54,202,120),fill=(*body_color,255)),d.line((180,68,235,35),fill=(45,48,55,255),width=8),d.line((70,118,45,65),fill=(65,70,78,255),width=7),d.line((228,112,263,68),fill=(65,70,78,255),width=7),d.ellipse((222,45,258,70),fill=(255,225,165,255))))
  wheel_y=112; wheel_x=(42,248); wheel_size=64
 else:
  width=390 if kind in ("car","truck") else 470
  body=save("body",(width,190),lambda d:(d.rounded_rectangle((20,60,width-18,145),radius=28,fill=(*body_color,255),outline=(25,30,38,255),width=5),d.polygon([(80,65),(125,12),(width-95,12),(width-45,65)],fill=(*body_color,255)),d.polygon([(137,26),(width-116,26),(width-77,62),(105,62)],fill=(105,160,185,210)),d.rectangle((width-30,82,width-17,112),fill=(255,220,150,255)),d.rectangle((20,92,34,120),fill=(210,48,42,255))))
  wheel_y=142; wheel_size=66
  wheel_x=(90,width-95) if kind!="bus" else (100,width-105)
 wheel=save("wheel",(wheel_size,wheel_size),lambda d:(d.ellipse((3,3,wheel_size-3,wheel_size-3),fill=(25,28,34,255),outline=(165,170,178,255),width=5),d.ellipse((wheel_size*.32,wheel_size*.32,wheel_size*.68,wheel_size*.68),fill=(155,165,174,255))))
 rig=[{"id":"body","asset":body,"x":0,"y":-35,"pivot":[150 if kind=="motorcycle" else 180,90]}]
 for i,x in enumerate(wheel_x):
  rig.append({"id":f"wheel_{i}","parent":"body","asset":wheel,"x":x-(150 if kind=="motorcycle" else 180),"y":wheel_y-90,"pivot":[wheel_size/2,wheel_size/2]})
 return rig

def vehicle_part_motion(kind: str, speed_mps: float, duration: float, fps: int, wetness: float=0.0) -> dict[str,Any]:
 dynamics=vehicle_dynamics(kind,speed_mps,wetness=wetness)
 count=max(2,math.ceil(float(duration)*int(fps)))
 result={"body":{"keyframes":[{"time":0,"y":0,"rotation":0},{"time":float(duration),"y":dynamics["suspension_displacement_m"]*18,"rotation":0.4}],"easing":"linear"}}
 for wheel in ("wheel_0","wheel_1"):
  keys=[]
  for i in range(count+1):
   t=float(duration)*i/count
   keys.append({"time":round(t,5),"rotation":round(dynamics["wheel_rotation_degrees_per_second"]*t,3)})
  result[wheel]={"keyframes":keys,"easing":"linear"}
 return result
