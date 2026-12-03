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


## Living-image scenes

Still images can be composed as independent transparent background plates with optional
parallax depth, animated rain, and pulsing light. A character rig can keep the same locked
identity while its eyes and mouth use named image states:

- Each facial rig part may define `states: {open: "...", closed: "..."}`.
- A scene sprite selects states with `part_states.<part_id>` time/state keyframes.
- To drive the mouth from a local narration file, set project-level
  `audio_lipsync: { "asset": "assets/dialogue.wav", "part_id": "mouth", "threshold": 0.018 }`.
  FFmpeg decodes supported local audio formats; the renderer derives open/closed mouth
  keyframes from the audio envelope. The audio asset must live inside the project folder.
- The current audio lip-sync is offline amplitude-based mouth opening/closing, not
  phoneme-level visemes. Accurate Marathi/English syllable shapes and emotional facial
  acting are a later quality layer.

The runnable 5.5-second example is `living_image_scene.json`. Generate its own local
artwork and render it with:

```bash
python -m untraced_2d_engine.examples.build_rig_demo
python untraced_2d_engine/examples/build_living_scene.py
python -m untraced_2d_engine.cli untraced_2d_engine/examples/living_image_scene.json --output /tmp/untraced-living-frames --aspect 9:16 --fps 24
``

The background plates and facial overlays are authored locally. User-supplied character
and background images can use the same layered scene format once separated into transparent
parts; a single flattened image cannot reveal hidden areas behind moving limbs, so those
areas need to be reconstructed or supplied as separate layers.

## Preparing existing character artwork for animation (offline)

Run the local atlas authoring helper:

```bash
python -m untraced_2d_engine.rig_authoring character_atlas.png rig_spec.json --output assets/hero_v1
```

The spec uses pixel rectangles for transparent separated parts (head, torso, arms,
legs, eyes and mouth), optional joint pivots, and named face states. It emits
reusable PNG layers and an identity-locked `character.json` manifest for the renderer.
An example spec is in `character_atlas_spec.example.json`.

A flattened PNG alone cannot reveal hidden pixels behind moving limbs or hair.
Such areas must be reconstructed, and parts must be separated into a transparent
atlas before this deterministic offline helper can package them. No paid service,
hosted AI, or generation credits are used.
