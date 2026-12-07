# Owned 2D render performance profile

The owned Pillow/FFmpeg renderer writes lossless PNG intermediates with a low
compression level to reduce CPU time spent compressing every frame. H.264 exports
use a speed-oriented animation profile by default (veryfast, CRF 23, animation
tune, automatic threads).

The profile can be adjusted without code changes:

- UNTRACED_2D_FFMPEG_PRESET: one of ultrafast, superfast, veryfast, faster,
  fast, medium, or slow. Invalid values fall back to veryfast.
- UNTRACED_2D_FFMPEG_CRF: integer quality setting, clamped to 16-28; default
  is 23. Higher values encode faster/smaller but reduce visual quality.

These changes optimize local 2D frame storage and final H.264 encoding. They do
not accelerate remote AI image inference or promise a fixed end-to-end render
time. Image generation remains deliberately checkpointed one scene at a time
until per-scene writes, quota reservations, retries, and workflow coordination
are safe for bounded parallel workers. Do not increase that concurrency by
changing a batch-size constant alone.

For a valid before/after benchmark, render the same approved project, aspect,
FPS, and hardware twice and compare frame-render time separately from encode
time. Keep the current lossless intermediate-frame path and visual QC until a
streaming encoder can preserve crossfade ordering and checkpoint recovery.
