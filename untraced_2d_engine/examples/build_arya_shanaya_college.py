"""Build a local, multi-scene Arya & Shanaya college-bike anime sequence.

All artwork is original procedural Pillow art and all motion is rendered by the
owned UNTRACED 2D engine. No hosted image/video API or paid credits are used.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from untraced_2d_engine.engine import encode_video, render_project
import untraced_2d_engine.examples.build_rig_demo as rig_art


def campus_background(path: Path, riding: bool = False) -> None:
    w, h = 1080, 1920
    image = Image.new("RGBA", (w, h), (178, 211, 229, 255))
    d = ImageDraw.Draw(image)
    d.rectangle((0, 0, w, 850), fill=(164, 207, 231, 255))
    d.ellipse((760, 120, 1000, 360), fill=(255, 224, 160, 255))
    # distant college buildings and tree-lined campus
    for x, bw, bh in [(35, 250, 390), (340, 300, 470), (720, 330, 420)]:
        d.rectangle((x, 850-bh, x+bw, 850), fill=(197, 190, 174, 255))
        d.rectangle((x+18, 850-bh+25, x+bw-18, 850), fill=(219, 211, 191, 255))
        for wx in range(x+35, x+bw-25, 58):
            for wy in range(850-bh+65, 820, 82):
                d.rectangle((wx, wy, wx+25, wy+38), fill=(112, 159, 177, 255))
    d.rectangle((0, 850, w, 1180), fill=(91, 151, 102, 255))
    for x in range(20, 1080, 145):
        d.rectangle((x+45, 650, x+62, 990), fill=(104, 77, 55, 255))
        d.ellipse((x, 555, x+150, 760), fill=(54, 121, 78, 255))
        d.ellipse((x+30, 520, x+125, 690), fill=(68, 139, 88, 255))
    d.rectangle((0, 1180, w, h), fill=(91, 100, 103, 255))
    d.polygon([(0, 1320), (1080, 1320), (1080, 1920), (0, 1920)], fill=(73, 82, 87, 255))
    d.line((540, 1320, 540, 1920), fill=(230, 216, 164, 255), width=10)
    for y in range(1380, 1900, 170):
        d.line((510, y, 570, y+55), fill=(239, 228, 191, 255), width=7)
    if not riding:
        # parked motorcycle, side-on, with visible wheels and frame
        d.ellipse((260, 1050, 490, 1280), outline=(22, 27, 34, 255), width=20)
        d.ellipse((630, 1050, 860, 1280), outline=(22, 27, 34, 255), width=20)
        d.line((375, 1160, 520, 1005, 745, 1160, 375, 1160), fill=(38, 44, 52, 255), width=24)
        d.polygon([(465, 1020), (635, 1020), (690, 1080), (495, 1080)], fill=(177, 42, 49, 255))
        d.rounded_rectangle((480, 970, 650, 1018), radius=18, fill=(28, 32, 40, 255))
        d.line((690, 1080, 770, 1000, 820, 1000), fill=(27, 31, 39, 255), width=16)
        d.ellipse((805, 984, 842, 1021), fill=(255, 235, 177, 255))
        d.line((480, 1120, 350, 1060), fill=(26, 31, 39, 255), width=15)
    else:
        # road streaks create a sense of forward travel behind the riders
        for y in range(1330, 1900, 95):
            d.line((0, y, 1080, y-35), fill=(125, 135, 137, 255), width=4)
    image.save(path)


def make_rigs(asset_root: Path) -> tuple[list[dict], list[dict]]:
    old_assets = rig_art.ASSETS
    old_palette = (rig_art.HAIR, rig_art.HAIR_LIGHT, rig_art.JACKET, rig_art.JACKET_LIGHT, rig_art.PANTS)
    try:
        rig_art.ASSETS = asset_root / "arya"
        rig_art.ASSETS.mkdir(parents=True, exist_ok=True)
        rig_art.HAIR, rig_art.HAIR_LIGHT = (20, 24, 38, 255), (57, 66, 91, 255)
        rig_art.JACKET, rig_art.JACKET_LIGHT, rig_art.PANTS = (28, 43, 69, 255), (65, 91, 126, 255), (27, 37, 57, 255)
        arya = rig_art.main()

        rig_art.ASSETS = asset_root / "shanaya"
        rig_art.ASSETS.mkdir(parents=True, exist_ok=True)
        rig_art.HAIR, rig_art.HAIR_LIGHT = (91, 48, 35, 255), (151, 91, 62, 255)
        rig_art.JACKET, rig_art.JACKET_LIGHT, rig_art.PANTS = (133, 52, 77, 255), (196, 105, 125, 255), (48, 52, 73, 255)
        original_head = rig_art.paint_head

        def long_hair_head(draw):
            # Long chestnut side locks, then the face and fringe.
            draw.polygon([(110, 70), (132, 35), (165, 22), (188, 39), (216, 15),
                          (253, 62), (248, 370), (224, 430), (211, 270),
                          (130, 275), (116, 430), (91, 370)], fill=rig_art.HAIR)
            original_head(draw)
            draw.polygon([(119, 145), (139, 110), (144, 330), (124, 395), (108, 355)], fill=rig_art.HAIR_LIGHT)
            draw.polygon([(224, 125), (245, 155), (254, 360), (235, 420), (220, 335)], fill=rig_art.HAIR_LIGHT)

        rig_art.paint_head = long_hair_head
        shanaya = rig_art.main()
        rig_art.paint_head = original_head
    finally:
        rig_art.ASSETS = old_assets
        rig_art.HAIR, rig_art.HAIR_LIGHT, rig_art.JACKET, rig_art.JACKET_LIGHT, rig_art.PANTS = old_palette

    pivots = {"left_arm": [189, 15], "right_arm": [75, 15], "left_leg": [123, 12], "right_leg": [81, 12]}
    for rig, folder in ((arya, "arya"), (shanaya, "shanaya")):
        for part in rig:
            # The shared demo artist writes a generic asset prefix; rewrite only
            # the returned manifest paths to this character's own isolated folder.
            part["asset"] = part["asset"].replace("assets/hero_rig/", f"assets/{folder}/")
            if "states" in part:
                part["states"] = {state: asset.replace("assets/hero_rig/", f"assets/{folder}/")
                                  for state, asset in part["states"].items()}
            if part["id"] in pivots:
                part["pivot"] = pivots[part["id"]]
    return arya, shanaya


def sprite(cid: str, x: float, y: float, scale: float, part_motion=None, keyframes=None, part_states=None):
    value = {"id": cid, "character_id": cid, "x": x, "y": y, "scale": scale}
    if part_motion: value["part_motion"] = part_motion
    if keyframes: value["keyframes"] = keyframes
    if part_states: value["part_states"] = part_states
    return value


def build(output_dir: str | Path, fps: int = 24) -> dict:
    out = Path(output_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    assets = out / "assets"
    assets.mkdir(exist_ok=True)
    campus_background(assets / "campus.png")
    campus_background(assets / "road.png", riding=True)
    arya, shanaya = make_rigs(assets)
    characters = {
        "arya": {"display_name": "Arya", "identity_lock": True, "rig": arya},
        "shanaya": {"display_name": "Shanaya", "identity_lock": True, "rig": shanaya},
    }
    idle_bob = {"torso": {"keyframes": [{"time": 0, "y": 0}, {"time": 0.8, "y": -5}, {"time": 1.6, "y": 0}]}}
    walk_legs = {
        "left_leg": {"keyframes": [{"time": 0, "rotation": -12}, {"time": .4, "rotation": 15}, {"time": .8, "rotation": -12}]},
        "right_leg": {"keyframes": [{"time": 0, "rotation": 12}, {"time": .4, "rotation": -15}, {"time": .8, "rotation": 12}]},
        "left_arm": {"keyframes": [{"time": 0, "rotation": 12}, {"time": .4, "rotation": -12}, {"time": .8, "rotation": 12}]},
        "right_arm": {"keyframes": [{"time": 0, "rotation": -12}, {"time": .4, "rotation": 12}, {"time": .8, "rotation": -12}]},
        **idle_bob,
    }
    scenes = [
        {"id": "arya_waits_at_college", "duration": 3, "background": "assets/campus.png",
         "sprites": [
             sprite("arya", 405, 1150, .43, part_motion=idle_bob,
                    part_states={"eyes": [{"time": 0, "state": "open"}, {"time": 1.4, "state": "closed"}, {"time": 1.55, "state": "open"}]}),
         ]},
        {"id": "shanaya_walks_to_arya", "duration": 3, "background": "assets/campus.png",
         "sprites": [
             sprite("arya", 405, 1150, .43, part_motion=idle_bob),
             sprite("shanaya", 690, 1150, .40, part_motion=walk_legs,
                    keyframes=[{"time": 0, "x": 900, "y": 1150}, {"time": 3, "x": 690, "y": 1150}]),
         ]},
        {"id": "they_get_on_the_bike", "duration": 3, "background": "assets/campus.png",
         "sprites": [
             sprite("arya", 500, 1045, .34, part_motion={"right_arm": {"keyframes": [{"time": 0, "rotation": 0}, {"time": 1, "rotation": -25}, {"time": 3, "rotation": 0}]}}),
             sprite("shanaya", 615, 1010, .32, part_motion={"head": {"keyframes": [{"time": 0, "rotation": 0}, {"time": 1.5, "rotation": 8}, {"time": 3, "rotation": 0}]}}),
         ]},
        {"id": "ride_together_to_college", "duration": 4, "background": "assets/road.png",
         "camera": {"parallax_pixels": 18},
         "sprites": [
             sprite("arya", 495, 1030, .34,
                    part_motion={"torso": {"keyframes": [{"time": 0, "y": 0}, {"time": 1, "y": -7}, {"time": 2, "y": 0}, {"time": 3, "y": -7}, {"time": 4, "y": 0}]},
                                 "head": {"keyframes": [{"time": 0, "rotation": -2}, {"time": 2, "rotation": 1}, {"time": 4, "rotation": -2}]}}),
             sprite("shanaya", 610, 1000, .32,
                    part_motion={"head": {"keyframes": [{"time": 0, "rotation": 5}, {"time": 2, "rotation": -4}, {"time": 4, "rotation": 5}]},
                                 "torso": {"keyframes": [{"time": 0, "y": 0}, {"time": 1, "y": -5}, {"time": 2, "y": 0}, {"time": 3, "y": -5}, {"time": 4, "y": 0}]}}),
         ]},
    ]
    project = {"title": "Arya & Shanaya — A Ride to College", "fps": int(fps),
               "characters": characters, "scenes": scenes,
               "transition": {"type": "crossfade", "duration": .25}}
    project_path = out / "project.json"
    project_path.write_text(json.dumps(project, indent=2) + "\n", encoding="utf-8")
    frames = out / "frames"
    rendered = render_project(project_path, frames, aspect="9:16", fps=int(fps))
    video = encode_video(frames, out / "arya-shanaya-college.mp4", fps=int(fps))
    return {"render": rendered, "video": video, "bytes": Path(video).stat().st_size}


if __name__ == "__main__":
    dest = sys.argv[1] if len(sys.argv) > 1 else "arya_shanaya_output"
    print(json.dumps(build(dest), indent=2))
