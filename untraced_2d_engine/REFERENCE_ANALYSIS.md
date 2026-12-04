# Reference video analysis

The analyzer turns a source MP4/MOV into a measurable shot breakdown. It uses
FFprobe for duration, resolution and frame rate, then FFmpeg's scene-change
filter to estimate cut timestamps. It can optionally extract one midpoint frame
per detected shot for human review.

Install FFmpeg and FFprobe on PATH, then run from the repository root:

```bash
python -m untraced_2d_engine.reference_analysis_cli reference.mp4 \
  --output reports/reference_analysis.json \
  --frames-dir reports/reference_frames
```

Tune cut sensitivity with `--threshold` (0..1) and suppress very short
segments with `--min-shot-duration`. Scene detection is an estimate: fast
motion, flashes, fades and animation cuts may need human correction. The
report does not infer character identity, emotion, camera intent or animation
quality; those are separate modules in the production pipeline.
