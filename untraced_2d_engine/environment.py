"""Deterministic environmental state and weather-to-scene response for UNTRACED."""
from __future__ import annotations
import math
from typing import Any

def derive_environment(description: str, duration: float = 6.0) -> dict[str, Any]:
    text=(description or "").lower()
    def has(*words): return any(w in text for w in words)
    if has("heavy rain","downpour","storm","वादळ","मुसळधार"): rain=0.95
    elif has("rain","rainy","drizzle","पाऊस","पावस"): rain=0.58
    else: rain=0.0
    wind=0.85 if has("gale","strong wind","storm","वादळ","जोराचा वारा") else (0.42 if has("wind","breeze","वारा") else 0.08)
    fog=0.82 if has("dense fog","thick fog","दाट धुके") else (0.48 if has("fog","mist","धुके") else 0.0)
    snow=0.8 if has("heavy snow","blizzard","हिमवादळ") else (0.5 if has("snow","snowfall","बर्फ") else 0.0)
    dust=0.7 if has("dust storm","sandstorm","धुळीचे वादळ") else (0.35 if has("dust","धूळ") else 0.0)
    thunder=bool(has("thunder","lightning","विजा","मेघगर्जना"))
    night=bool(has("night","midnight","रात्र","अंधार"))
    wetness=min(1.0, rain*0.9 + (0.1 if has("wet road","ओला रस्ता") else 0))
    visibility=max(0.18,1.0-0.68*fog-0.35*dust-0.18*snow)
    return {"weather":"storm" if thunder or rain>0.8 else "rain" if rain else "snow" if snow else "fog" if fog else "dust" if dust else "clear",
      "rain_intensity":rain,"wind_speed_factor":wind,"fog_density":fog,"snow_intensity":snow,
      "dust_density":dust,"lightning":thunder,"night":night,"ground_wetness":wetness,
      "visibility":round(visibility,3),"duration_seconds":max(0.1,float(duration)),
      "physics_model":"deterministic_environment_v1"}

def weather_effects(environment: dict[str, Any]) -> dict[str, Any]:
    rain=float(environment.get("rain_intensity",0))
    wind=float(environment.get("wind_speed_factor",0))
    fog=float(environment.get("fog_density",0))
    snow=float(environment.get("snow_intensity",0))
    return {"rain":{"enabled":rain>0,"intensity":rain,"count":round(180*rain),"speed":round(260+180*wind),"wind_angle_degrees":round(22*wind)},
      "snow":{"enabled":snow>0,"intensity":snow,"count":round(130*snow),"drift":wind},
      "fog":{"enabled":fog>0,"density":fog,"visibility":environment.get("visibility",1)},
      "wet_surface":{"enabled":environment.get("ground_wetness",0)>0,"wetness":environment.get("ground_wetness",0),"reflection_strength":round(0.12+0.42*environment.get("ground_wetness",0),3)},
      "lightning":{"enabled":bool(environment.get("lightning")),"flash_curve":"short_double_flash"}}

def wet_tire_spray(environment: dict[str, Any], speed_mps: float) -> float:
    speed=max(0.0,float(speed_mps))
    return round(min(1.0,float(environment.get("ground_wetness",0))*min(1.0,speed/18.0)),3)

def damped_wind_displacement(time_seconds: float, wind_factor: float, natural_hz: float=0.7) -> float:
    """Bounded sway response for trees, loose fabric and hanging objects."""
    t=max(0.0,float(time_seconds)); w=max(0.0,min(1.0,float(wind_factor)))
    return round(7.5*w*math.sin(2*math.pi*natural_hz*t),4)

def apply_environment_to_background(path, environment: dict[str, Any]) -> None:
    """Add low-cost wet-ground reflections, puddles and weather haze to a generated background."""
    from PIL import Image, ImageDraw, ImageFilter
    image=Image.open(path).convert("RGBA"); w,h=image.size
    wet=float(environment.get("ground_wetness",0)); fog=float(environment.get("fog_density",0))
    if wet>0:
        overlay=Image.new("RGBA",image.size,(0,0,0,0)); d=ImageDraw.Draw(overlay)
        horizon=int(h*0.70)
        d.rectangle((0,horizon,w,h),fill=(14,24,39,round(28+65*wet)))
        for i in range(13):
            x=(i*83+29)%w; y=horizon+((i*47)%(h-horizon))
            width=22+(i%4)*19
            d.ellipse((x,y,x+width,y+max(2,width//7)),fill=(155,185,205,round(16+34*wet)))
        image=Image.alpha_composite(image,overlay.filter(ImageFilter.GaussianBlur(2)))
    if fog>0:
        haze=Image.new("RGBA",image.size,(175,195,207,round(26+76*fog)))
        image=Image.alpha_composite(image,haze.filter(ImageFilter.GaussianBlur(18)))
    image.convert("RGB").save(path,quality=94)
