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


## UNTRACED script-to-video production pipeline (native 60 fps)

The Pratu/Rutuja production pipeline parses a six-scene UTF-8 script, creates
`scenes_plan.json` with per-scene visual prompts and dialogue, reuses the owned
local scene builder, retimes its keyframes to the script/audio durations, renders
1080x1920 frames at native 60 fps, mixes supplied scene WAV files, writes an SRT
sidecar and burns subtitles into the final MP4.

Put optional dialogue recordings in `audio/scene_1.wav` through
`audio/scene_6.wav`. A scene's visual duration is extended when its WAV is
longer than the scripted interval. Missing scene recordings are not replaced by
fake speech or silent WAV files. If no scene audio is supplied, the MP4 is
rendered without an audio stream. Subtitle line timing is estimated within each
scene by text length; exact word-level alignment requires authored timestamps.

Marathi captions require a Devanagari font. Supply a Noto Sans Devanagari TTF
file with `--subtitle-font` when the runner does not already have that font.

Example:

```bash
python -m untraced_2d_engine.script_to_pipeline_cli story.txt \
  --output-dir ./pratu_rutuja_pipeline \
  --audio-dir ./pratu_rutuja_pipeline/audio \
  --subtitle-font ./assets/NotoSansDevanagari-Regular.ttf \
  --music ./audio/college-score.wav \
  --ambience ./audio/campus-ambience.wav
```

The pipeline fails rather than reporting success if FFmpeg fails, the rendered
frame count is wrong, the final MP4 is empty, or the output is not 1080x1920 at
60/1 fps. The script parser creates authored visual prompt text; it does not
pretend that text prompts alone generate new artwork. Character and background
art remain the locally owned scene builder's assets.
