# Script-first hybrid asset workflow

UNTRACED resolves every script scene independently using this order:

1. Read the approved script and create explicit per-scene requirements: background, character still, prop still, and/or animation.
2. Search imported bundles whose exact license is approved and whose file hashes still match.
3. Reuse matching backgrounds, character artwork, props, sprite sequences and QC-approved animation clips.
4. If a still image is missing (background, character reference or prop), queue only that image for Google Flow. Flow is image-only in this workflow: do not invoke Flow video generation and do not spend Flow video credits.
5. If an animation clip is missing, queue a motion job for the owned UNTRACED 2D engine. The engine must build/animate the character rig using keyframes, motion tracks, expressions, camera moves, parallax and compositing as appropriate.
6. Do not render until required images are available and engine motion jobs pass QC.

The planner is implemented in `untraced_2d_engine.scene_asset_workflow.plan_scene_assets`. It emits two separate queues:
- `flow_requests`: still-image requests only (background, character, prop).
- `engine_motion_jobs`: animation requests only, routed to `untraced_2d_engine`.

Animation clips imported from a website must have an explicitly reviewed frame list, FPS, loop setting and QC approval in `animation_clips`. Sprite-sheet grid, frame order, identity, FPS or parallax depth are never guessed. A sheet that has not been sliced and reviewed is not treated as a ready animation clip.

No Flow video credits are used. No paid image provider or slideshow fallback is used. Unapproved or unclear-license packs are ignored/quarantined. Attribution is carried into the final plan.

## Asset source catalogue

The source list is maintained in `untraced_2d_engine/asset_sources.json`. A source being listed does not automatically approve every pack on that website. The importer must verify each pack's exact grant, and any login-only, unclear or unsupported download remains manual/quarantined.
