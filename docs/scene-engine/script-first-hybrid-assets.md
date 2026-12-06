# Script-first hybrid asset workflow

UNTRACED resolves every scene independently using this order:

1. Read the approved script and its scene breakdown.
2. Require explicit `assets_needed` entries for each scene: background, character, prop and/or animation, with tags and (for motion) duration/motion brief.
3. Search imported bundles whose exact license is approved and whose file hashes still match.
4. Reuse static assets only for the matching visual role. Reuse an animation only when its bundle manifest contains a human/QC-approved `animation_clips` entry with an explicit frame list and FPS.
5. Queue only missing requirements for Google Flow, carrying scene description, tags, style, aspect ratio, character reference ID and motion brief.
6. Do not render until every required Flow request has completed and passed visual/continuity QC.

The planner is implemented in `untraced_2d_engine.scene_asset_workflow.plan_scene_assets`. It emits a Flow request queue manifest, not a claim that Google Flow has already executed the requests. The authenticated desktop Flow worker must pick up those requests and write completion status/assets before rendering.

No paid image provider is used as fallback. No still image is substituted for a missing animation, and no slideshow fallback is permitted. Unapproved or unclear-license packs are ignored/quarantined. Attribution is carried into the final plan.
