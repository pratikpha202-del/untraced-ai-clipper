# UNTRACED Master Gap List — CPU-only production

Updated: 2026-12-10

## Non-negotiable runtime policy

- Phone is the control surface; no local computer, Colab, CUDA, NVIDIA GPU, ComfyUI or GPU worker is required or supported in production.
- Animation and MP4 rendering run on a remote CPU runner using the owned Python/Pillow/OpenCV/FFmpeg stack.
- Hosted image generation and visual QC are separate upstream services. Their free-tier quotas can pause work; retries must preserve durable checkpoints and must never switch to paid services or a GPU runtime.
- Rhubarb phoneme lip-sync is optional and CPU-based. If the binary is unavailable, the requested mode must fail clearly; do not silently claim phoneme accuracy.
- Google Drive remains the intended private project asset store. A project is not considered backed up until upload and restore have both been verified.

## Demo cleanup

- The Pratu–Rutuja demo builder, demo script, storyboard, demo-specific tests and demo-only script-to-video renderer were removed from the active branch.
- Generic script parsing, character-bible generation, scene planning and authored-clip assembly remain available without demo character names or a fixed scene count.
- Legacy ComfyUI/GPU adapters, queue endpoint, setup guides and launcher notebooks were removed from the active production branch.
- D1 migrations 0014 and 0015 remain as historical schema migrations only; they are no longer applied by the deployment workflow and their queue endpoint is disabled.

## Production acceptance gates

A story is complete only after every applicable gate passes:

1. Approved script and dynamic scene plan are persisted.
2. Character Bible has unique stable IDs and reference/rig assets are generated from the script.
3. Scene images are generated, independently reviewed for identity, outfit, anatomy and scene match, and failed assets are regenerated with recorded reasons.
4. Character rig parts pass structural checks and independent visual QC.
5. Dialogue, narration, music and ambience are assembled; lip-sync mode is identified accurately.
6. Every scene is animated by the owned rig renderer; still-image slideshows are not accepted as finished animation.
7. Final MP4 is verified for 9:16 dimensions, frame rate, duration, audio presence and non-empty output.
8. Independent temporal/video QC passes; only then is a preview sent for user approval.
9. Approved outputs are checkpointed to private Drive and publishing occurs only after explicit approval.

## Current code-level status

- The owned CPU 2D renderer and FFmpeg output validation remain the production rendering core.
- The script planner is now demo-independent; it produces scene plans and character bibles for arbitrary story scripts. Clip assembly requires authored scene clips and fails if any clip is missing.
- The authenticated character visual-QC bridge calls the hosted Image Worker and fails closed on unavailable, malformed or uncertain results.
- The production character-image stage no longer selects a local ComfyUI or CUDA backend.
- PR #307 adds an optional CPU Rhubarb phoneme-lip-sync bridge. CI tests the adapter contract; this does not prove the binary is installed on the live runner.
- No claim of a completed real horror-story MP4, live runner deployment, successful Drive restore, or full end-to-end approval is made by this document.

## Remaining live acceptance

- Verify the deployed CPU render runner is reachable and can render a multi-scene story without GPU/Colab dependencies.
- Verify character reference and rig generation plus the hosted visual-QC request against the live Worker.
- Verify private Drive checkpoint upload and restore using the existing authorized connection; do not prompt for repeated OAuth unless verification proves the token invalid.
- Resume the current approved story from its latest durable checkpoint and render one verified 9:16 MP4.
- Verify Telegram shows one editable active-stage status and sends only the video preview for approval.
- Verify recovery resumes at the first missing durable checkpoint without duplicating completed scenes.

## Safety and cost boundaries

- No paid API, paid fallback, billing activation, R2 dependency, local GPU, Colab or public ComfyUI endpoint.
- Quota exhaustion or missing credentials must pause the affected stage with a precise reason; never mark the project complete.
- CI proves tested code contracts only. It does not prove live credentials, current project progress, Drive access, visual quality or a finished episode.
