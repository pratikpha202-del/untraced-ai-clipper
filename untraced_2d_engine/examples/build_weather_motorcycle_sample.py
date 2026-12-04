"""Render a deterministic rainy-night motorcycle scene without image providers."""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from untraced_2d_engine.engine import encode_video, render_project
from untraced_2d_engine.procedural_art import build_image_less_project


def build_sample(output_dir: str | Path, fps: int = 24) -> dict:
    out = Path(output_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    source = {
        "title": "UNTRACED Rainy Night Motorcycle Ride",
        "fps": int(fps),
        "characters": {},
        "scenes": [{
            "id": "rainy-motorcycle-road",
            "duration_seconds": 6,
            "visual_description": (
                "cinematic rainy night on a wet urban highway, heavy rain, "
                "strong wind, fog, reflective wet asphalt and distant city lights"
            ),
            "action": "a motorcycle rides steadily through the rain on the wet road",
            "emotion": "tense",
            "character_ids": [],
            "vehicle_speed_mps": 12.0,
        }],
    }
    project = build_image_less_project(source, out)
    scene = project["scenes"][0]
    dynamics = scene.get("vehicle_dynamics") or {}
    if project.get("image_generation_provider") != "none":
        raise RuntimeError("Sample unexpectedly selected an image provider")
    if dynamics.get("vehicle_type") != "motorcycle":
        raise RuntimeError("Motorcycle rig was not compiled")
    if scene["environment"].get("rain_intensity", 0) <= 0:
        raise RuntimeError("Rain environment was not detected")
    if not any(sprite.get("motion_model") == "automotive_wheel_kinematics"
               for sprite in scene.get("sprites", [])):
        raise RuntimeError("Motorcycle wheel motion was not compiled")

    project_path = out / "project.json"
    project_path.write_text(json.dumps(project, indent=2) + "\n", encoding="utf-8")
    frames = out / "frames"
    rendered = render_project(project_path, frames, aspect="9:16", fps=int(fps))
    video = encode_video(frames, out / "untraced-rainy-motorcycle-sample.mp4", fps=int(fps))
    return {
        "render": rendered,
        "video": video,
        "bytes": Path(video).stat().st_size,
        "vehicle": dynamics,
        "weather": scene["environment"],
        "image_provider": project["image_generation_provider"],
    }


if __name__ == "__main__":
    destination = sys.argv[1] if len(sys.argv) > 1 else "/tmp/untraced-rainy-motorcycle"
    rate = int(sys.argv[2]) if len(sys.argv) > 2 else 24
    print(json.dumps(build_sample(destination, rate), indent=2))
