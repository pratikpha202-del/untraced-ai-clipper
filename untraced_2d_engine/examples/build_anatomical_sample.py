"""Render a fully image-provider-free anatomical character sample."""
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
        "title": "UNTRACED Anatomy and Physiology Walk Test",
        "fps": int(fps),
        "characters": {
            "traveler": {
                "description": "young traveler wearing a dark blue rain jacket, trousers and white shoes"
            }
        },
        "scenes": [{
            "id": "anatomy-walk",
            "duration_seconds": 6,
            "visual_description": "rainy railway station platform at night with distant train, fog and warm platform lights",
            "action": "The traveler walks forward slowly",
            "emotion": "afraid",
            "character_ids": ["traveler"],
        }],
    }
    project = build_image_less_project(source, out)
    if project.get("image_generation_provider") != "none":
        raise RuntimeError("Sample unexpectedly selected an image provider")
    project_path = out / "project.json"
    project_path.write_text(json.dumps(project, indent=2) + "\n", encoding="utf-8")
    frames = out / "frames"
    rendered = render_project(project_path, frames, aspect="9:16", fps=int(fps))
    video = encode_video(frames, out / "untraced-anatomy-physiology-sample.mp4", fps=int(fps))
    return {
        "render": rendered,
        "video": video,
        "bytes": Path(video).stat().st_size,
        "characters": list(project["characters"]),
        "rig_parts": [part["id"] for part in project["characters"]["traveler"]["rig"]],
        "motion_channels": sorted(project["scenes"][0]["sprites"][0]["part_motion"]),
        "image_provider": project["image_generation_provider"],
    }


if __name__ == "__main__":
    destination = sys.argv[1] if len(sys.argv) > 1 else "/tmp/untraced-anatomy-sample"
    rate = int(sys.argv[2]) if len(sys.argv) > 2 else 24
    print(json.dumps(build_sample(destination, rate), indent=2))
