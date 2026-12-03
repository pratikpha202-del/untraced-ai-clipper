# Articulated character demo

This example demonstrates a single project-locked character rendered from six locally generated transparent PNG layers: head, torso, two arms, and two legs.

## Run locally

From the repository root:

```bash
python -m untraced_2d_engine.examples.build_demo
python -m untraced_2d_engine.examples.build_rig_demo
python - <<'PY'
from untraced_2d_engine.engine import render_project, encode_video
result = render_project("untraced_2d_engine/examples/rig_project.json", "/tmp/untraced-rig-frames", aspect="9:16", fps=24)
encode_video("/tmp/untraced-rig-frames", "/tmp/untraced-rig-demo.mp4", fps=24)
print(result)
PY
```

The scene timeline demonstrates a resting pose, a waving arm with a head turn, and a simple alternating leg/arm step. All artwork is generated with Pillow in the repository; no hosted AI generation or free-credit service is used.

## Current limitations

This is a cutout/keyframe rig. Rig parts can define a local `pivot: [x, y]` in their cropped PNG coordinates. When present, the scene's `x`/`y` motion anchors that joint (for example, a shoulder or hip) and rotations keep it stationary. Parts without a pivot retain center-based rotation for backward compatibility. The walking example now coordinates alternating leg and opposite arm swings with a subtle torso/head bounce; it is still a stylized pose cycle, not foot-locked locomotion. There is no inverse kinematics, mesh deformation, automatic lip-sync, or hand-drawn in-betweening. The character identity and its source layers remain fixed across scenes. The next quality step is refining the pivot-aware artwork and adding expression/viseme layers.
