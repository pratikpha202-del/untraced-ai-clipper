# 5-second character prototype

This demo creates its own original 2D artwork locally with Pillow. It does not call an AI image/video service and uses no generation credits.

From repository root:

```bash
python -m pip install "Pillow>=10,<13"
python untraced_2d_engine/examples/build_demo.py
python -m untraced_2d_engine.cli untraced_2d_engine/examples/project.json --output /tmp/untraced-demo-frames --aspect 9:16 --fps 24
ffmpeg -hide_banner -y -framerate 24 -i /tmp/untraced-demo-frames/frame_%06d.png -c:v libx264 -pix_fmt yuv420p -movflags +faststart /tmp/untraced-demo.mp4
```

The five-second sequence contains one original character in neutral, sad and surprised expressions against a rainy night city, with keyframed body-position/rotation changes. This is an early procedural prototype—not final hand-drawn anime quality. It proves the asset-generation and local-render pipeline before adding articulated limb rigs, mouth shapes, blink cycles, camera moves and parallax.


## Articulated character rigs

A character can now define a stable, project-owned rig in `characters.<character_id>.rig`.
Each rig part has a unique `id`, a local `asset`, and optional local `x`, `y`,
`scale`, `rotation`, and `opacity` values. Scene sprites reference the same
`character_id` and animate only named parts through `part_motion`; keyframes use
the same local-time and smoothstep/linear easing rules as the root sprite.

Example:

```json
{
  "characters": {
    "hero_v1": {
      "identity_lock": true,
      "rig": [
        {"id": "body", "asset": "assets/hero_body.png", "x": 0, "y": 0},
        {"id": "head", "asset": "assets/hero_head.png", "x": 0, "y": -180},
        {"id": "right_arm", "asset": "assets/hero_arm_r.png", "x": 90, "y": -40}
      ]
    }
  },
  "scenes": [{
    "duration": 2,
    "background": "assets/background.png",
    "sprites": [{
      "character_id": "hero_v1",
      "x": 540,
      "y": 1100,
      "part_motion": {
        "right_arm": {
          "keyframes": [
            {"time": 0, "rotation": -10},
            {"time": 1, "rotation": 35},
            {"time": 2, "rotation": -10}
          ]
        }
      }
    }]
  }]
}
```

Rig assets are resolved from the project folder and cannot escape it. Part IDs must be
unique; scene motion that names an unknown part is rejected. The renderer supports
independent part position, scale, rotation and opacity animation. This is a deterministic
cutout rig foundation; it does not yet provide automatic inverse kinematics, mesh
deformation or hand-drawn in-between frames.


## Cinematic rig artwork v2

The articulated demo now uses locally authored 3x supersampled character layers with additional facial structure, iris highlights, hair strands, jacket seams, fabric folds, and shaded clothing. The project scales those source layers into the same 9:16 composition while retaining the project-locked character identity and independent body-part motion. This improves edge quality and visual detail without hosted generation services or AI credits.

This is still an authored 2D illustration and cutout-rig prototype—not a finished hand-drawn anime production. Matching a specific reference image closely requires that reference artwork to be supplied and separated into consistent animation layers; fluid character acting also needs more in-between drawings and articulated hand/face parts.
