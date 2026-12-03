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
