## Script-to-scene compiler

A structured narration/shot plan can now be compiled into renderer-ready JSON.
Each beat retains its narration, shot type and story-beat label, while its authored
visual block supplies a background/background layers, sprites, camera and effects.
If a duration is omitted, the compiler estimates it from narration word count and
the configured speaking rate (default 145 words/minute; minimum scene duration 2s).

Example:

```bash
python -m untraced_2d_engine.script_compiler untraced_2d_engine/examples/script_plan.example.json --output /tmp/untraced-script-project.json
python -m untraced_2d_engine.cli /tmp/untraced-script-project.json --output /tmp/untraced-script-frames --aspect 9:16 --fps 24
ffmpeg -hide_banner -y -framerate 24 -i /tmp/untraced-script-frames/frame_%06d.png -c:v libx264 -pix_fmt yuv420p /tmp/untraced-script.mp4
```

This compiler is deterministic and preserves narration; it does not generate new
character artwork, infer shot composition from free-form prose, or synthesize
voice/audio. Those remain separate AI storyboard, asset-generation and audio
pipeline capabilities. Supply approved visual assets and shot instructions in
the plan rather than expecting the compiler to invent them.
