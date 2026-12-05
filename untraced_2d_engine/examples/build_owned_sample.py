"""Build and render a 6-second, fully local articulated-character MP4 sample.

The artwork is original deterministic Pillow drawing. Rendering uses the owned
UNTRACED 2D engine and FFmpeg; no hosted model, API key, or paid credits.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from untraced_2d_engine.engine import encode_video, render_project
import untraced_2d_engine.examples.build_demo as demo_art
import untraced_2d_engine.examples.build_rig_demo as rig_art


def build_sample(output_dir: str | Path, fps: int = 30) -> dict:
    if not 1 <= int(fps) <= 60:
        raise ValueError("fps must be between 1 and 60")
    rate = int(fps)
    out = Path(output_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    assets = out / "assets"
    rig_dir = assets / "hero_rig"
    rig_dir.mkdir(parents=True, exist_ok=True)

    old_demo_assets, old_rig_assets = demo_art.ASSETS, rig_art.ASSETS
    try:
        demo_art.ASSETS = assets
        rig_art.ASSETS = rig_dir
        demo_art.background()
        rig = rig_art.main()
    finally:
        demo_art.ASSETS, rig_art.ASSETS = old_demo_assets, old_rig_assets

    # Joint anchors are local coordinates inside the cropped transparent PNGs.
    pivots = {
        "left_arm": [189, 15],
        "right_arm": [75, 15],
        "left_leg": [123, 12],
        "right_leg": [81, 12],
    }
    for part in rig:
        if part["id"] in pivots:
            part["pivot"] = pivots[part["id"]]

    characters = {
        "hero_v1": {
            "display_name": "UNTRACED Sample Hero",
            "identity_lock": True,
            "rig": rig,
        }
    }
    def sprite(part_motion=None, part_states=None, keyframes=None, performance=None):
        value = {
            "id": "hero",
            "character_id": "hero_v1",
            "x": 540,
            "y": 1220,
            "scale": 0.78,
        }
        if part_motion:
            value["part_motion"] = part_motion
        if part_states:
            value["part_states"] = part_states
        if keyframes:
            value["keyframes"] = keyframes
        if performance:
            value["performance"] = performance
        return value

    project = {
        "title": "UNTRACED Owned Animation — 6s Sample",
        "fps": rate,
        "characters": characters,
        "scenes": [
            {
                "id": "idle-and-blink",
                "duration": 2,
                "background": "assets/rainy_city_night.png",
                "effects": {"rain": {"count": 110, "speed": 300, "opacity": 70, "seed": 21}},
                "camera": {"parallax_pixels": 5},
                "sprites": [sprite(
                    part_motion={
                        "torso": {"keyframes": [{"time": 0, "y": 0}, {"time": 1, "y": -5}, {"time": 2, "y": 0}]},
                        "head": {"keyframes": [{"time": 0, "rotation": -1}, {"time": 1, "rotation": 2}, {"time": 2, "rotation": -1}]},
                    },
                    part_states={"eyes": [{"time": 0, "state": "open"}, {"time": 1.45, "state": "closed"}, {"time": 1.62, "state": "open"}]},
                )],
            },
            {
                "id": "wave",
                "duration": 2,
                "background": "assets/rainy_city_night.png",
                "effects": {"rain": {"count": 110, "speed": 300, "opacity": 70, "seed": 21}},
                "camera": {"parallax_pixels": 8},
                "sprites": [sprite(
                    performance={"action": "wave", "intensity": 0.85, "speed": 1.0},
                    part_motion={
                        "right_arm": {"keyframes": [
                            {"time": 0, "rotation": 0, "x": 113, "y": 63},
                            {"time": 0.45, "rotation": -42, "x": 121, "y": 35},
                            {"time": 0.9, "rotation": -8, "x": 121, "y": 35},
                            {"time": 1.35, "rotation": -42, "x": 121, "y": 35},
                            {"time": 2, "rotation": 0, "x": 113, "y": 63},
                        ]},
                        "head": {"keyframes": [{"time": 0, "rotation": 0}, {"time": 2, "rotation": 5}]},
                    },
                    part_states={"mouth": [{"time": 0, "state": "closed"}, {"time": 0.35, "state": "open"}, {"time": 0.7, "state": "closed"}, {"time": 1.05, "state": "open"}, {"time": 1.4, "state": "closed"}]},
                )],
            },
            {
                "id": "step-and-settle",
                "duration": 2,
                "background": "assets/rainy_city_night.png",
                "effects": {"rain": {"count": 110, "speed": 300, "opacity": 70, "seed": 21},
                            "glow": [{"x": 810, "y": 470, "radius": 110, "period": 2.4, "opacity": 65}]},
                "camera": {"parallax_pixels": 10},
                "sprites": [sprite(
                    performance={"action": "walk", "intensity": 0.9, "speed": 1.0},
                    keyframes=[{"time": 0, "x": 490}, {"time": 2, "x": 590}],
                    part_motion={
                        "left_leg": {"keyframes": [{"time": 0, "rotation": 0}, {"time": 0.5, "rotation": 18}, {"time": 1, "rotation": 0}, {"time": 1.5, "rotation": -12}, {"time": 2, "rotation": 0}]},
                        "right_leg": {"keyframes": [{"time": 0, "rotation": 0}, {"time": 0.5, "rotation": -18}, {"time": 1, "rotation": 0}, {"time": 1.5, "rotation": 12}, {"time": 2, "rotation": 0}]},
                        "left_arm": {"keyframes": [{"time": 0, "rotation": 0}, {"time": 1, "rotation": 9}, {"time": 2, "rotation": 0}]},
                        "right_arm": {"keyframes": [{"time": 0, "rotation": 0}, {"time": 1, "rotation": -9}, {"time": 2, "rotation": 0}]},
                        "torso": {"keyframes": [{"time": 0, "y": 0}, {"time": 1, "y": -12}, {"time": 2, "y": 0}]},
                    },
                )],
            },
        ],
        "transition": {"type": "crossfade", "duration": 0.2},
    }
    project_path = out / "project.json"
    project_path.write_text(json.dumps(project, indent=2) + "\n", encoding="utf-8")
    frames_dir = out / "frames"
    result = render_project(project_path, frames_dir, aspect="9:16", fps=rate)
    mp4 = encode_video(frames_dir, out / "untraced-owned-animation-sample.mp4", fps=rate)
    return {"render": result, "video": mp4, "video_bytes": Path(mp4).stat().st_size}


if __name__ == "__main__":
    output_dir = sys.argv[1] if len(sys.argv) > 1 else "owned_sample_output"
    fps = int(sys.argv[2]) if len(sys.argv) > 2 else 30
    print(json.dumps(build_sample(output_dir, fps=fps), indent=2))
