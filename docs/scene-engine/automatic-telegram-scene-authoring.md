# Automatic Telegram story → owned 2D scene authoring

This stage removes the manual `animation_scene_authoring` manifest handoff after a complete, QC-approved character rig pack is ready.

## Trigger and prerequisites

The Telegram render dispatcher enables `production.animation_auto_authoring.enabled` only when:

- the approved script and all saved scene prompts are complete
- every scene has a QC-passed private Google Drive image checkpoint
- the Character Bible is present
- every Character Bible character pack is marked ready, including its canonical reference, all 16 transparent PNG parts, and identity-locked QC-approved rig manifest
- narration, private Drive, YouTube connection and approval callback are available

When the final QC-approved character asset event is checkpointed, the Worker automatically dispatches the owned render using the saved project approval callback reference; the user does not need to send another /render command. The continuation is idempotent while a render is queued, running or awaiting approval. The GitHub Actions runner receives a compact project payload and restores only the scene-referenced character packs from the authenticated private Drive endpoint. Each file is checked against its saved SHA-256 and MIME checkpoint. A partial or unapproved rig blocks rendering.

## What the automatic author does

1. Compiles saved scene prompts and narration beats into stable scene IDs.
2. Matches visible characters only from explicit scene character IDs or names found in the approved scene text. If no character identity can be matched, it fails closed instead of inventing placement.
3. Restores QC-approved character rig manifests and IK chains.
4. Derives aligned eye-blink and closed/half/open mouth drawings from the already-approved eye and mouth PNG layers. Original source layers remain unchanged.
5. Authors a separate local procedural environment plate for every scene from its approved visual description. The flattened QC scene image is never reused as a background beneath an overlaid rig. At this stage the approved image pixels are not yet used for image-conditioned composition or background reconstruction; scene text drives the procedural plate, while the image checkpoint is a prerequisite/QC reference only.
6. Compiles camera movement, scene transitions, expression states and part-level body motion through the existing owned scene director.
7. Renders through the owned 2D engine and the existing technical MP4 QC / approval delivery path.

The authoring step is deterministic and uses no Flow, hosted image-generation API, paid service, credits, or slideshow fallback.

## Timing

Provider-specific animation prompts are restricted to 4/6/8-second clips. The owned renderer is not subject to that provider limit. When Telegram scene checkpoints contain source durations or start/end times, the automatic author restores those exact durations (0.1–180 seconds per scene) so the long-form render does not silently round every scene to a provider clip length.

## Important quality limits

- The local background path currently reuses UNTRACED's deterministic Pillow environment painter. It creates separate 540×960 plates for railway platforms, night bedrooms, classrooms, corridors/hospital passages, forests, villages/abandoned houses, cemeteries, temples and road/vehicle scenes, with lighting and weather cues. It is not a diffusion model, and its background detail/semantic coverage is limited by the available procedural scene templates.
- This automatic route does not yet run SAM/SAM2 + LaMa segmentation/inpainting against the approved scene image. The separate `scene_background_authoring` module still needs provisioned local model weights and independent QC callbacks before it can be used as an alternate background-reconstruction stage.
- Eye and mouth variants are derived by aligned transparent-layer transforms. They provide basic blink and three-state mouth motion, not hand-drawn phoneme-accurate visemes.
- Character packs must already be generated and independently QC-approved. This stage does not bypass the Cloudflare Workers AI daily quota or create hidden anatomy from a flattened reference.
- Visual rejection plans can be applied to scene visual descriptions, action and camera instructions, then both previews are rebuilt. If a feedback plan requests narration/audio changes, this path blocks rather than silently reusing the old voice track; voice regeneration must be connected first.
- The final MP4 gate checks technical integrity and sampled black frames. Independent temporal visual review for identity drift, anatomy, flicker, occlusion and lip-sync remains a separate release gate.
- CI and synthetic tests do not prove that a live Telegram project has completed or that its preview has been visually approved.

## Resume and privacy

All character art stays in the user's private Drive and is downloaded only by the authenticated render runner. The generated backgrounds and derived face-state files are ephemeral render inputs; they are not sent to Telegram or uploaded as public assets. The runner can be retried from saved private Drive rig checkpoints without regenerating the character pack.
