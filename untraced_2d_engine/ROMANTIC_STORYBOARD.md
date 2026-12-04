# Romantic reference — storyboard and camera plan

Source: `1795964796687239.mov` (48.0 s, 480×854, portrait 9:16, 24 fps).
The source was re-opened and sampled at 3, 9, 14, 20, 26, 34, 42 and 46 seconds.
These are visual observations from sampled frames, not a frame-by-frame motion trace.

## Reviewed visual storyboard

| Shot | Time range | Sampled visual evidence | Framing / blocking | Camera movement |
|---|---:|---|---|---|
| 1 | 00:00.000–00:12.000 | At 3 s, a dark-haired boy in a dark hoodie looks down at his phone. At 9 s, cut to a long-haired girl in a light embroidered top, seated by a window/moonlit night background, looking at her phone. | Separate medium portrait compositions; boy first, girl second. Cool blue night palette. | Unknown. Static framing vs subtle camera movement needs temporal tracking. |
| 2 | 00:12.000–00:17.708 | At 14 s, boy holding phone in a warm amber-lit setting; close crop emphasizes face, hand and phone. | Medium close-up, boy occupies right side; phone visible lower-left. Warm indoor bokeh. | Unknown. |
| 3 | 00:17.708–00:29.708 | At 20 s, extreme close-up of boy's eyes/face with phone-screen reflections; at 26 s, wider close portrait of him looking down at phone. | Emotional face detail followed by medium close-up; warm amber background. | Unknown. The sampled frames establish a framing change, not whether it is a camera move or an edit. |
| 4 | 00:29.708–00:48.000 | At 34 s, boy in a pensive close portrait; at 42 s, a wider rainy-window composition includes both characters; at 46 s, boy in side profile looking at phone, with rain/night ambience. | Close portrait, then wider two-character composition, then profile close-up. Cool rainy blue palette with warm practical light. | Unknown. Do not encode a push/pan until motion is measured across adjacent frames. |

Shot boundaries are FFmpeg scene-change estimates coalesced at 12.000, 17.708 and 29.708 seconds. The original source has not yet received a full frame-by-frame human review; the sampled observations above should not be treated as exhaustive.

## Camera keyframe contract

Each reviewed shot can be represented by a `camera` object with normalized center coordinates and scale. Times are local to the shot. Use `linear` for mechanical moves or `smoothstep` for gentle cinematic easing.

```json
{
  "camera": {
    "easing": "smoothstep",
    "keyframes": [
      { "time": 0.0, "center_x": 0.5, "center_y": 0.5, "scale": 1.0 },
      { "time": 2.0, "center_x": 0.5, "center_y": 0.48, "scale": 1.04 }
    ]
  }
}
```

This is a schema example, not a claim that the reference uses a push-in. Do not apply these example values as final reference matching without measured camera motion.

## Remaining reference-review work

- Sample adjacent frames densely around each shot and cut.
- Estimate global camera motion separately from character motion (feature matching / optical flow); record confidence and mark ambiguous cases unknown.
- Review all frames for exact expressions, gaze, hand/phone poses, transitions, light changes and the rainy two-character composition.
- Validate any authored camera path against source-frame landmarks before locking it.

## Next animation stage

The two-bone IK utility supplies mathematically constrained elbow/knee positions for a rigged arm or leg. It is a geometry primitive only: foot locking, gait, balance, mesh deformation and authored character assets remain separate work items. A flattened image cannot provide hidden limb pixels.
