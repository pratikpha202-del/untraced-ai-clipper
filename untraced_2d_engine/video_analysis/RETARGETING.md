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
