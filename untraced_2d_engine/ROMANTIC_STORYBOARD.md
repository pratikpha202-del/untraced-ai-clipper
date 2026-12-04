# Romantic reference — storyboard and camera plan

Source: `1795964796687239.mov` (48.0 s, 480×854, 9:16, 23.9584 fps).
Shot boundaries are the analyzer's coalesced scene-change estimates. They are
not a human-approved shot list. The original source frames must be reviewed
before locking composition, character blocking, expressions, or camera intent.

| Shot | Time range | Duration | Current evidence | Camera plan status |
|---|---:|---:|---|---|
| 1 | 00:00.000–00:12.000 | 12.000 s | Analyzer midpoint at 00:06.000 | Review frame; then choose locked/static or gentle push |
| 2 | 00:12.000–00:17.708 | 5.708 s | Analyzer midpoint at 00:14.854 | Review frame; plan transition and reframe |
| 3 | 00:17.708–00:29.708 | 12.000 s | Analyzer midpoint at 00:23.708 | Review frame; choose character-focused move |
| 4 | 00:29.708–00:48.000 | 18.292 s | Analyzer midpoint at 00:38.854 | Review frame; plan emotional hold and ending |

## Camera keyframe contract

Each reviewed shot can be represented by a `camera` object with normalized
center coordinates and scale. Times are local to the shot. Use `linear` for
mechanical moves or `smoothstep` for gentle cinematic easing.

```json
{
  "camera": {
    "easing": "smoothstep",
    "keyframes": [
      {"time": 0.0, "center_x": 0.5, "center_y": 0.5, "scale": 1.0},
      {"time": 2.0, "center_x": 0.5, "center_y": 0.48, "scale": 1.04}
    ]
  }
}
```

This is a schema example, not a claim that the reference uses a push-in. Do not
apply these example values as final reference matching without visual review.

## Required human review

For each shot record: framing (wide/medium/close), character screen positions,
visible action/pose, gaze/expression, background layers, lighting/palette,
transition type, and camera movement. If movement cannot be distinguished
from character motion, mark it unknown rather than guessing.

## Next animation stage

The new two-bone IK utility supplies mathematically constrained elbow/knee
positions for a rigged arm or leg. It is a geometry primitive only: foot
locking, gait, balance, mesh deformation, and authored character assets remain
separate work items. A flattened image cannot provide hidden limb pixels.
