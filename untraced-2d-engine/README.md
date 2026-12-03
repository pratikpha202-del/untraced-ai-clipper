# UNTRACED 2D Engine (Phase 1)

A deterministic, local-asset 2D scene renderer. Core production does not call hosted image/video generation APIs and consumes no AI credits.

## Requirements

- Python 3.10+
- Pillow (installed by the render-runner requirements)
- FFmpeg only when encoding PNG frames to MP4

## Project layout

Keep a project JSON file beside its private `assets/` folder. Use transparent PNG character layers and a full-bleed background image. The engine rejects asset paths that escape the project folder.

## Run

From the repository root:

```bash
python -m untraced_2d_engine.cli /path/to/project.json --output /tmp/untraced-frames --aspect 9:16
```

The example schema template lives in this folder. The importable Python package is `untraced_2d_engine/`. For a real project, provide `assets/background.png` and `assets/character.png` in a real project folder before rendering.

## JSON contract

- `fps`: 1–60 (default 24)
- `scenes[]`: `duration`, `background`, optional `sprites[]`
- Sprite: `asset`, center coordinates `x/y`, `scale`, `rotation`, `opacity`
- Optional `keyframes[]`: timestamped values for x/y/scale/rotation/opacity; values are linearly interpolated.

Phase 1 intentionally focuses on deterministic frame composition and motion keyframes. Rigged character parts, expression switching, camera/parallax, lip-sync, subtitles, and automatic integration with the approval workflow are subsequent phases—not yet implemented.
