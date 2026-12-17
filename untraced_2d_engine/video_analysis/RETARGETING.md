# Source pose to 2D rig retargeting

The `retarget_pose_sequence` adapter converts **already measured** timestamped
full-body landmarks into root-position and limb-rotation keyframes.

It is not a pose detector, person segmenter, background in-painter, or video
replacement pipeline. Those stages must provide trustworthy data and clean
assets before a source reel can be rendered.

## Input contract

Pass at least two frames. Each frame has a strictly increasing `time` in
seconds and a `landmarks` mapping. Landmark coordinates are normalized to
the source frame (0..1) and may include a `visibility` confidence (0..1).
The default mapping expects shoulders, elbows, wrists, hips, knees and ankles
for both sides.

## Example

```python
from untraced_2d_engine.video_analysis import retarget_pose_sequence

motion = retarget_pose_sequence(pose_frames, target_width=1080, target_height=1920)
animation_sprite = motion["sprite"]
```

The returned sprite contains root `keyframes` and per-part
`part_motion[part_id].keyframes`. A project adapter must map the part IDs to
the exact IDs and pivots in the selected authored rig; verify local rotation
conventions before rendering.

## Production gates still outstanding

- Extract source MP4 frames and timestamps (the existing video analyzer does this).
- Run a real full-body pose estimator and normalize its landmark schema.
- Track identity across occlusion and reject low-confidence / identity switches.
- Segment the source person and produce temporally stable alpha masks.
- Reconstruct background pixels hidden by the person; where they never appear,
  use reviewed manual/background plate reconstruction rather than inventing pixels.
- Map motion onto the actual 16-part rig hierarchy and verify pivots, facing,
  limb lengths, occlusion order and foot contact.
- Composite replacement frames, preserve source audio/music, verify duration and
  aspect ratio, upload the final preview to Drive, then request Telegram approval.

Until these stages are implemented and an actual source reel passes visual
review, this adapter alone must not be described as completed character
replacement.


## Binding to an authored 16-part rig

When a complete identity-locked character manifest is available, use
`retarget_pose_to_character_rig(frames, character)`. It validates all 16
required part IDs and explicit pivots for the eight arm/leg segments. It
converts measured segment angles into parent-local rotation deltas relative to
the first valid source frame and emits root translation/scale keyframes.
This avoids forcing source-world angles directly onto a differently posed
character. The manifest's limb hierarchy and pivot placement still need visual
verification in the renderer; the adapter does not invent missing artwork.

The video-analysis pipeline accepts the optional `character_rig` argument to
produce this bound output. Without it, the generic retargeter remains available
for analysis only.

## Frame compositing and source audio

`composite_replacement_frames` accepts aligned source frames, grayscale
person masks, a clean background plate and transparent rendered rig frames.
It replaces masked source pixels only where the clean plate is opaque, then
overlays the replacement rig. It fails closed on frame-count, size or
background-coverage mismatch.

`compose_replacement_video` runs that compositor and uses FFmpeg to encode
the output while carrying the source audio track. It can enforce a vertical
9:16 frame ratio. It does **not** segment dialogue from music or regenerate
spoken dialogue; source audio is carried as-is. Callers must supply masks and
replacement rig frames at the full output frame rate. The current analyzer's
sparse pose samples are not a full-rate mask sequence.

These utilities are integration building blocks, not a finished Telegram
workflow. Drive upload, Telegram preview/approval, publishing, temporal mask
stabilization, full-rate segmentation and visual review remain external gates.
