# UNTRACED Video-to-Animation Analysis

This local, deterministic stage inspects a source video before any reconstruction work.

## Current implementation

- Uses FFprobe to read duration, dimensions, frame rate, codecs and audio presence.
- Uses FFmpeg to extract timestamped representative JPEG frames.
- Computes a simple frame-to-frame mean absolute pixel-difference score when Pillow is available.
- Writes `video_analysis.json` with frame paths, metadata, motion scores and explicit capability boundaries.

## What it does not do

- It does not create anime artwork or separate clean character/body/vehicle/background assets.
- It does not infer hidden pixels behind foreground objects.
- It does not produce pose landmarks, segmentation masks, character rigs or final animation.
- A frame-difference score is not semantic understanding or object tracking.

## Next stages

1. Optional local pose estimation: numeric landmarks only, with model/dependency checks.
2. Optional segmentation: masks with confidence and human review; masks are not finished cutouts.
3. Reconstruction review: annotate missing/occluded regions and approve source assets.
4. Rig retargeting: map reviewed motion to an authored 2D character rig.
5. Owned renderer: render and validate the resulting animation.

No paid API, cloud inference, automatic model download, or paid fallback is used.

## Optional CPU pose-to-rig stage

The optional local MediaPipe dependency is pinned in `render-runner/requirements.txt`.
After FFmpeg extracts source samples, call `analyze_video_to_rig_motion(source,
output_dir, sample_fps=8)` to produce timestamped full-body measurements and
the existing renderer-shaped root/limb keyframes. This stage is CPU-only and
fails closed when a sampled frame has no sufficiently confident full-body pose.

This does **not** remove the original person, reconstruct hidden background,
track identity through occlusion, or render the replacement character. Those
remain separate required stages; never deliver this motion JSON as a finished
Reel.

## Optional CPU person masks

The source pose pipeline also creates a grayscale soft-alpha PNG for each
sampled source frame using local MediaPipe Selfie Segmentation. The mask paths
are recorded in `source_pose_motion.json`. These are per-frame estimates for
review and downstream compositing, not temporally stabilized mattes.

A mask does not erase the source person or recover background pixels hidden
behind them. No clean background plate or final replacement video is produced
by this stage. Occlusions, motion blur, mask edges and missed limbs require
review before compositing.

## Conservative background plate reconstruction

The pose pipeline now creates `background/background_plate.png` and a
per-pixel coverage map by averaging only pixels classified as background in
sampled frames. This works only when the camera is locked and the background
is static/aligned. The plate is transparent wherever no sample ever exposed
the background; those holes require manual repair. Camera motion, moving
backgrounds, segmentation errors and motion blur can produce ghosts or holes.
This is not a general video inpainting solution and must be visually reviewed.
