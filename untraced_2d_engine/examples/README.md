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

## Script-driven scene changes, dialogue and subtitles (v2)

A story plan can now carry a speaker, dialogue line, subtitle toggle, acting notes
and approved wardrobe-variant labels per scene. The local renderer draws the
speaker/dialogue bar into each frame, after the camera pass so captions remain
screen-readable. Example:

```bash
python -m untraced_2d_engine.script_compiler untraced_2d_engine/examples/script_driven_story.example.json --output /tmp/untraced-story-project.json
python -m untraced_2d_engine.cli /tmp/untraced-story-project.json --output /tmp/untraced-story-frames --aspect 9:16 --fps 24
ffmpeg -hide_banner -y -framerate 24 -i /tmp/untraced-story-frames/frame_%06d.png -c:v libx264 -pix_fmt yuv420p /tmp/untraced-story.mp4
```

Each scene's `visual.background` and sprite assets must point to real, approved
files inside the project folder. Acting and wardrobe fields are preserved as
production metadata; they do not magically redraw a character, recolor clothing,
or invent a cafe/street/room background. To make those changes visible, supply
the corresponding approved background and character/outfit assets (or rig variants)
for that scene. This is deliberate: character identity locks must not be broken
by automatic recoloring. The subtitle renderer is real; generated speech/audio
and phoneme-accurate dialogue lip-sync remain separate pipeline steps.


## Generic script planning and authored clip assembly

The script planner accepts a variable number of scenes and derives a character
bible from the current story. It does not contain demo characters or generate
artwork from text prompts. To assemble a finished video, provide one reviewed
scene clip per parsed scene; missing clips fail closed.

```bash
python -m untraced_2d_engine.script_to_pipeline_cli story.txt \
  --output-dir ./story-output \
  --clips-dir ./story-output/clips \
  --audio-dir ./story-output/audio
```

The final assembly validates 1080x1920 vertical video at 60 fps and includes
narration only when matching scene audio files are supplied. The generic planner
can also be used without clips to produce the scene plan, prompts and character
bible for the next production stages.
