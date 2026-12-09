# UNTRACED engine — simple operating model

## The rule

The owned UNTRACED engine is the production system. Colab is an optional, temporary GPU worker. It may accelerate scene-image generation when a GPU, model, tested API workflow and queue secret are available. It is never the source of truth and never owns project checkpoints.

If Colab disconnects, has no GPU, loses its runtime, or its model/workflow is unavailable:
- do not mark a scene complete;
- do not discard or duplicate saved checkpoints;
- do not block CPU-capable owned stages;
- keep the job paused at the exact missing GPU-dependent stage, or continue with an explicitly selected owned procedural mode;
- never silently replace real animation with a still-image slideshow.

## User-facing workflow

1. Send the story and approve the script in Telegram.
2. UNTRACED prepares the character bible, scene plan, narration and durable scene checkpoints.
3. The owned engine handles character/rig preparation, scene compilation, 2D motion, camera, audio assembly, encoding and technical final QC.
4. Optional Colab may produce source keyframes through the authenticated outbound queue. Returned images remain `generated_unreviewed` until independent visual QC passes.
5. UNTRACED resumes from the saved scene checkpoint, authors the renderer manifest, renders, checks the MP4 and asks for final approval.

The user should only see the current stage and one actionable failure, not internal provider settings.

## Internal modules

| Module | Responsibility |
|---|---|
| Story / Character Bible | Stable character IDs, identity descriptions and scene mapping |
| Scene planner | Script beats, scene timing, action and camera intent |
| Asset & rig stage | Separate transparent parts, rig manifest and identity QC |
| Image worker (optional GPU) | Source keyframes only; never final animation |
| Independent image QC | Character/style/anatomy/scene review; fail closed if reviewer unavailable |
| Animation compiler | Background plates, character placements, motion/expression/camera tracks |
| Owned 2D renderer | Rig motion, parallax, transitions and frame generation |
| Audio stage | Narration/dialogue, timing, SFX/music and muxing |
| Final QC | MP4/audio integrity plus sampled-frame and temporal review |
| Supervisor | Durable checkpoints, retries, idempotency and single Telegram status |

## Colab helper requirements

The notebook `notebooks/UNTRACED_Colab_Optional_GPU_Helper.ipynb` is a convenience bootstrap. It:
- detects whether Colab actually allocated a GPU;
- prepares the repo and FFmpeg;
- mounts Drive and looks for model files under `MyDrive/UNTRACED/models/`;
- expects a tested ComfyUI API workflow at `MyDrive/UNTRACED/workflows/untraced_scene_api.json`;
- keeps ComfyUI bound to loopback and uses the authenticated outbound queue;
- does not create a public tunnel or expose port 8188.

Colab free GPU availability is not guaranteed. The model and workflow must be compatible; a file being present is not proof. Generated frames are unreviewed until the independent QC worker approves them. No paid provider or paid fallback is allowed.

## Release truth

A green unit test proves only the tested code contract. A live GPU test proves the helper can generate an image. A complete story acceptance test additionally needs an inspected non-slideshow MP4 with narration, stable characters, real motion and passed final QC. Never conflate these milestones.
