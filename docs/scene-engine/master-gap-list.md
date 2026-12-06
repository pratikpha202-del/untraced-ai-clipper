# UNTRACED 2D Scene Engine — Master Gap List

Last updated: 2026-12-06 (active-project implementation audit)

## Current live project audit — 2026-12-06

Active project: `20261205T075421Z-5-friend-12th-class-8a356529`

### Live status supplied by project owner
- Script approved; narration and narration source ready.
- Production pack running; 48/48 scene prompts and 48/48 source image files exist.
- Image QC: 0/48 passed; 47 pending, 1 retry_pending (Scene 1, temporary vision-provider failure); 0 rejected, 0 manual review, 0 source unusable.
- Character Bible currently identifies 5 characters. Character references/rigs: 0/5 characters ready and 0/80 parts checkpointed.
- YouTube and private Google Drive are connected.
- Owned 2D animation is blocked because rig assets and a complete animation project manifest are absent.
- These live counters are from the owner-provided Telegram `/status`, not a direct D1/Drive query.

### Verified code and deployment state
- PR #181: per-scene QC defect and correction details in Telegram status — merged, deployed, tests passed.
- PR #182: unique checkpoint-based QC continuation workflow IDs — merged, deployed, tests passed.
- PR #183: dynamic Character Bible + canonical reference/16-part rig asset generation workflow — merged; Cloudflare deployment #121 succeeded. Its workflow is connected to the Master Agent render gate and is dispatched only after all scene images pass QC and are in private Drive.
- PR #184: targeted character-rig part correction retries (maximum three QC attempts) — merged; Python/Cloudflare/render-runner checks passed on PR; main Python test workflow was still running at last audit.
- PR #185: fixes the manual `/produce` QC-resume workflow ID to use the checkpoint-based helper — merged at `b9d445909e66c78391e2b0750896ce55a1597393`; Cloudflare Worker tests passed and the Cloudflare deployment workflow completed successfully. The main Studio Python test job was still running at last audit.
- No live scene QC pass, character asset generation, or finished animation render is proven by these repository checks.

### Actual scene-image behavior — important distinction
- The current image stage first reviews an existing Drive/Telegram scene image. If it passes, the original is reused and migrated/checkpointed in private Drive.
- If a real visual QC defect is found, the stage generates a new 2D-anime frame using the approved scene prompt and locked Character Bible, with targeted correction instructions and bounded retries.
- A temporary vision-provider timeout is not treated as a visual defect: the original is preserved and QC is retried later. This avoids spending image quota without evidence that the image is wrong.
- **Not implemented:** image-to-image anime stylization of the existing scene image. The existing source image is not currently passed as a visual reference to the scene-image generator. A source image that passes QC is reused as-is, even if it is not already in the intended anime style. This does not yet satisfy the requested “use the scene images as references and turn them into our consistent anime” workflow.
- Scene-image generation currently uses text-to-image FLUX.1 schnell. The separate FLUX.2 Klein reference-input route is currently used for character rig assets, not scene-image stylization.

### Remaining production blockers — ordered
1. **Scene-image anime reference workflow.** Add a private, free-only image-conditioned scene generation path: use each existing scene image as composition/action/environment reference, while enforcing the approved script and locked five-character designs. Output must be a new coherent 2D anime frame; run independent Image QC; preserve source originals; checkpoint the approved anime output to private Drive. If image-conditioned generation is unavailable or quota is exhausted, pause safely; no paid fallback.
2. **Resume current 48-scene QC.** Re-run Scene 1 vision review after the temporary provider failure. Complete all 48 scene checks. For genuine defects, generate corrected/new anime frames; for QC PASS, retain the approved result and save it to private Drive. Do not mark images ready until 48/48 pass.
3. **Generate canonical character references and rig parts.** After the scene QC/Drive gate passes, automatically run the already merged Character Asset workflow for the five script-derived characters: one canonical reference + 16 transparent PNG parts each (80 total), private Drive checkpoints and independent visual QC. Apply targeted part-only retries; unresolved issues go to manual review.
4. **Compile a complete animation project from the approved story and generated assets.** Existing `script_compiler.py` compiles a fully authored shot plan; `script_to_pipeline.py` can parse a script and produce a generic prompt/scene plan in `--plan-only` mode. These are not yet an automatic compiler from this Telegram project's saved Character Bible, 48 scene prompts/images and rig manifests into renderer-ready `animation_project` + `animation_assets`. The six-scene Pratu/Rutuja pipeline is a separate specialized example, not the universal production compiler.
5. **Connect compiler output to the production render gate.** `dispatchApprovedRender` correctly refuses slideshow fallback and requires animation scenes plus rig assets (or explicit image-less mode). The production workflow still needs to create, validate, persist and attach the animation manifest/assets automatically before dispatch.
6. **Independent final MP4 QC and repair loop.** Add frame sampling and review for identity drift, anatomy, motion continuity, flicker, camera/occlusion, narration timing, lip-sync and audio. Failed scenes should be corrected selectively and rerendered; require approval after bounded retries.
7. **Production observability.** Extend Telegram status with per-scene anime-reference generation, image QC, private Drive checkpoint, character-reference/rig-part, animation-manifest, render and final-video-QC states. Keep the single edited progress message and milestone notifications.

### Do not mark complete until
- 48/48 approved anime scene frames are QC-passed and saved in private Drive.
- 5/5 canonical character references and 80/80 required rig parts are QC-passed and checkpointed.
- Renderer-ready animation manifest and all asset references validate for all scenes.
- Actual non-slideshow 2D MP4 is rendered and independently QC-reviewed.
- No paid APIs, billing activation, credits or paid fallback are introduced.

---

Last updated: 2026-12-05 (production blocker audit appended)

## Latest realism pass (PR branch `feat/realism-scene-rendering-v1`)
- Implemented in branch: deterministic delayed-follow spring-lag is now enabled on the bedroom hero's head and both arms (0.07 s delay; bounded 2 px / 1.2°), with regression coverage. This is a bounded delayed-keyframe approximation, not a physical spring solver; jacket/hair mesh deformation remains open.
- Implemented in branch: timed expression cross-fades for rigged eye/mouth states; the authored state boundaries now have eased in-between frames instead of hard asset swaps.
- Implemented in branch: bedroom wall texture and a separately depth-layered furniture/practical-lamp plate; the bedroom now has distant city, wall/furniture, window/curtain and foreground-bed depth planes.
- Implemented in branch: restrained deterministic head/torso/arm overlap and increased scene camera parallax for the bedroom proof shot.
- Pending verification: full unit suite, production MP4 render, frame-by-frame visual inspection and a fresh Gemini score. None of the above is yet accepted as photorealistic or production-quality.

This is the cumulative implementation backlog. Research notes are not counted as completed engineering. A capability is marked **implemented** only after code exists; it is marked **verified** only after the relevant automated tests and rendered output have been inspected. All PR #132 statuses below apply to its feature branch only; nothing here implies merge or production deployment.


## Latest production / brand update (PR #170 branch `feat/strict-owned-animation-production-gate`)
- Implemented in branch: UNTRACED outro now uses a distinctive serif display wordmark, metallic champagne-gold gradient, compass/trace emblem, refined letter spacing, gold divider and premium charcoal background. The creator credit remains `BY PRATIK`; the end-card remains aspect-aware for 9:16, 16:9 and 4:5.
- Implemented in branch: the outro append path now handles source videos with no audio by generating silence only for the source-video duration before concatenating the 2.8-second outro. This avoids the previous unbounded-silence risk.
- Added in branch: tests cover all three end-card aspect ratios, visible gold pixels, unsupported aspect rejection and an FFmpeg integration case for a silent source video.
- Pending verification: run the new tests in CI and inspect actual long-form and vertical rendered frames/video. The logo change is code-backed, not yet accepted as visually verified until those checks pass.

- Latest visual enhancement: the end-card background now includes a locally generated cinematic illustration layer—soft gold bokeh, atmospheric light rays and subtle orbit arcs—behind the logo. It is deterministic and has no remote image dependency; visual review remains pending CI/artifact inspection.


## Production project blocker audit — 2026-12-05

### Active project: `20261205T075421Z-5-friend-12th-class-8a356529`

Reported production snapshot (user-supplied; live D1 record was not independently queried):
- Approved script, narration, narration source and 48/48 scene prompts are ready.
- 48/48 scene image source files exist, but image QC is 0/48 and private Drive migration is incomplete.
- Owned 2D render is correctly blocked because no complete `animation_project` / `animation_assets` rig manifest exists.
- YouTube and private Google Drive connections are reported connected.
- No production error was reported.

### Implemented in branch `fix/reuse-existing-scene-images-for-qc` — pending CI

- Added a bounded, validated Telegram source-image downloader. It resolves a Telegram `file_id`, checks the returned path, image MIME type and 15 MB private-Drive size limit, then downloads the existing image bytes.
- Updated the Image Quality Supervisor stage to inspect an existing Telegram scene image before generating a replacement. If it passes, the exact original bytes are migrated to private Google Drive without spending image-generation quota. If it fails, its defect-specific correction prompt seeds the remaining bounded regeneration attempts; repeated failure remains escalated to manual review.
- Added unit coverage for successful source retrieval, non-image rejection, oversize rejection and missing credentials.
- Additional QC hardening in this branch: Gemini image payload MIME is detected from PNG/JPEG/WEBP byte signatures instead of incorrectly labeling every source as JPEG; unit tests cover all three formats and unsupported/truncated input.
- This change does **not** mark any of the active project's 48 images as approved. The live project must run through the deployed Worker and Gemini vision review before its counters can change.

### P0 — Active project completion blockers

1. **Resume existing-image QC + private Drive migration.** Deploy the source-image reuse change, then resume the exact project. Expected path: source image → independent Gemini QC → private Drive upload → D1 checkpoint, one scene at a time. Preserve original source IDs and completed checkpoints. Do not regenerate an image that passes QC.
2. **Generate real separated character-rig assets.** The current owned renderer validates pre-separated transparent character parts and scene backgrounds; it does not create them from a character bible or a composite scene image. Build a dedicated art/segmentation stage that outputs transparent, identity-locked head, torso, upper/lower arms, hands, upper/lower legs, feet, eye/mouth expression states and scene backgrounds, plus a manifest mapping every asset. Every generated part needs its own QC and character-identity comparison. Do not fake a rig by treating full scene images as sprites.
3. **Compile the animation project from the approved story.** Generate and validate character IDs, scene action, timings, motion tracks, camera, transitions and asset references. Enforce complete rig coverage for every speaking/visible character before render dispatch.
4. **Run the production render only after both gates pass.** Require 48/48 image QC + private Drive migration and a complete animation manifest/assets registry. Keep slideshow fallback disabled.
5. **Independent final MP4 QC.** Inspect scene-level frames and motion continuity, identity drift, anatomy, flicker, camera/occlusion, audio presence and timing. Route failed scenes to targeted correction and rerender; require manual approval after bounded retries.

### P1 — Production reliability and continuity

- Add an idempotent project-resume command/event for QC and rig-generation checkpoints; no duplicate image generation or Drive uploads.
- Expose per-scene state: source available, QC attempt/result, Drive object ID, rig parts complete, animation manifest state, render state and final video QC.
- Keep long-form 16:9 and vertical 9:16 approvals independent; any revision invalidates both approvals and requires fresh previews.
- Keep Telegram status as one edited progress message plus milestone notifications; never send private scene image assets to Telegram.
- Verify connected YouTube/Drive tokens and permissions in the live environment; repository code and CI do not prove OAuth is currently usable.

### Verification rule for this project

The supplied 48/48 source-file count is not an image-QC pass. A scene counts as image-ready only after Gemini returns PASS and its approved bytes are stored in the user's private Drive. A scene counts as animation-ready only after all required transparent rig parts and its animation manifest validate. A final video counts as accepted only after independent MP4 review and the required user approvals.

## Reference framework

The current study track draws on:
- IIT Bombay CS675 — Computer Graphics (camera/viewing transforms, visibility, rendering and animation).
- IIT Delhi COL781 — Computer Graphics (projection, visibility, shading, skeletal animation and skinning).
- IIT Madras CS6360 — Computer Graphics (camera transforms, hierarchical scene graphs, Z-buffer and animation).
- *Fundamentals of Computer Graphics* — Peter Shirley and Steve Marschner.
- *Computer Graphics: Principles and Practice* — Hughes et al.

## Implemented / verification status

| Capability | Status | Evidence / limitation |
|---|---|---|
| Camera keyframe interpolation with smoothstep | Verified on PR #132 branch | Regression tests pass for interpolation and endpoint holds |
| Full-frame camera pan / zoom transform | Verified on PR #132 branch | Regression tests cover dimensions and pixel change |
| Depth-weighted background parallax | Verified on PR #132 branch | Normalized depth 0..1; 0 = far plane, 1 = near plane |
| Zoom-compensated parallax | Verified on PR #132 branch | Pre-composite offset compensates the production camera's zoomed composite so final screen-space pan remains depth-weighted |
| Legacy `scale` keyframes normalized to `zoom` | Verified on PR #132 branch | Regression test added; normalization shared by camera and background passes |
| Production-path parallax integration test | Verified on PR #132 branch | CI renders animated pan + zoom and measures relative displacement across far/mid/near markers |
| Multi-plane parallax MP4 preview | Visually inspected on PR #132 branch | 1080×1920, 24 FPS, 4 seconds; start/middle/end frames inspected and visible depth-dependent movement confirmed |
| Rigid head constraints | Verified on PR #132 branch | Head raster silhouette remains rigid, translation/rotation are bounded, and torso breathing scale is not inherited; this is not vertex-weighted mesh deformation |
| Separate head and hair layers | Implemented and tested on PR #132 branch | Hair can receive independent bounded secondary motion; visual preview inspected |
| Deterministic idle secondary motion | Implemented and tested on PR #132 branch | Bounded deterministic torso/hair channels; current emotional preview motion remains subtle |
| Frame-aware blink poses | Implemented; cross-fade upgrade in realism branch pending CI | Added eased cross-fades between eye/mouth state drawings to reduce hard pose snaps; still requires rendered-frame inspection |
| Character rim-light wrap and scene light pools | Visually inspected on PR #132 branch | Directional edge light on isolated character layers and soft background light pools; stylized 2D approximation |
| Emotional bedroom MP4 | Visually inspected on PR #132 branch | 1080×1920, 24 FPS, 5.5 seconds, 132 frames; blink sequence and stable head placement visible; no audio stream in this preview |
| Latest PR #132 CI | Passed on latest head `e4d656e8731169ce4297bce94c86630437a8cc22` | Studio tests, owned animation director tests, render runner tests and all 2D demo render jobs succeeded |

## Open gaps — prioritized

### P0 — Depth-aware compositing and occlusion
- Add an explicit per-layer depth/order contract instead of relying only on array draw order.
- Support foreground occluder layers that can cover characters (for example: door frames, foliage, furniture, rain-window layers).
- Define deterministic sorting and tie-breaking for equal depth.
- Add alpha-mask support for partial occlusion (character behind railing, doorway, table, etc.).
- Preserve legacy scenes that only use the existing `sprites` array and `background_layers`.

### P0 — Character source-art quality and deformation
- Remove central facial seams from imported/generated character atlases where the seam is baked into source artwork. The procedural anatomical head has no intentional center seam; arbitrary external artwork still needs asset-level cleanup.
- Add golden-frame / landmark regression comparisons for face silhouette across a complete idle/blink cycle.
- Add true mesh or deformable-vector skinning only if required by the target art style; current rigid raster-head constraints do not provide vertex-weighted deformation.
- Improve expressive body acting: new subtle torso/head/arm overlap is authored in the realism branch; cloth/hair mesh deformation and a convincing posture shift remain open.

### P1 — Motivated lighting
- Add tests for light-pool falloff and intensity bounds across multiple scene layouts.
- Current rim wrap and light pools are stylized 2D approximations, not physically based global illumination. Real cast shadows, surface normals, perspective-correct light response and volumetric scattering remain open.

### P1 — Camera and depth correctness
- Add camera boundary / edge-fill behavior so pans and zoom-outs do not expose unintended empty borders.
- Define whether depth affects only pan or also scale, blur and atmospheric perspective; implement each as an explicit opt-in rather than silently changing existing scenes.
- Add rendered-scene regression coverage for legacy camera `scale` keyframes across every render pass.
- Bedroom multi-plane depth layers now authored in realism branch (city, furniture/practical lamp, window/curtains, foreground bed); production MP4 still needs inspection to prove the separation is visually convincing.

### P1 — Scene graph and transforms
- Introduce parent/child transforms for scene groups while preserving current flat-scene compatibility.
- Support transform pivots and inherited opacity/visibility for grouped assets.
- Add tests for nested translation, rotation and scale composition.

### P1 — Audio and performance validation
- Add muxed narration/audio preview and verify audio/video duration and sync.
- Add phoneme/viseme-driven lip-sync validation; mouth keyframe generation from amplitude alone is not phoneme-accurate lip-sync.
- Measure render time and memory for representative 9:16 and 16:9 scenes.

### P2 — Rendering quality and performance
- Establish explicit alpha-compositing and color-space behavior for layered assets.
- Add reusable asset caching and bounds-aware rendering for moving layers.
- Add golden-frame regression comparisons with controlled tolerances, alongside behavioral tests.

## Acceptance rule

No item moves to **verified** based on a passing helper-only unit test. It needs a production-path test and, where visual behavior matters, an inspected rendered frame or MP4. PRs stay unmerged and production stays unchanged until explicitly authorized.


## Rejected-project QC recovery — 2026-12-05

- Implemented on branch `fix/resume-rejected-project-image-qc`: the scheduled supervisor now detects stale `video_rejected` projects whose approved script and saved scene images remain pending Image QC and/or private Drive migration.
- Recovery queues the existing `auto_image_resume` workflow, which reuses saved Telegram image IDs and checkpoints; it does not rebuild the character/scene pack or regenerate images that pass QC.
- Updated `/produce` to accept this recoverable `video_rejected` state, and updated the approved-project context gate to permit it only for an explicit `auto_image_resume` workflow; ordinary approval callbacks still cannot resume a rejected project.
- Safety guard: projects awaiting explicit user revision feedback (`render.feedback_request.status = awaiting_text`) are excluded so automatic QC recovery cannot consume or overwrite the user's correction message.
- Duplicate guard: deterministic 45-minute workflow IDs prevent overlapping scheduled ticks from queueing the same recovery more than once per window.
- Verification update (2026-12-05): PR #172 merged to `main` as `f757ad803eb8a13ccf1edf0b342056f47f45ae0a`.
- CI: Cloudflare Telegram Worker Tests PASS; UNTRACED Studio Tests PASS, including Python unit tests and the full `untraced_2d_engine/tests` suite.
- Production deployment: PASS. D1 schema migrations completed; dedicated Image Worker deployed; Telegram Worker/Workflow deployed; private runtime secrets installed; Telegram webhook registered.
- Runtime limitation: the active project's D1 state and Telegram workflow queue are not directly readable from this GitHub integration. Therefore the reported project (48/48 source images, 0/48 QC) is **not yet verified as resumed**, and no image is counted as QC-passed or Drive-migrated without live project evidence.
- Remaining P0: verify live QC/Drive migration for the active project; author genuine separated transparent character rig assets; compile and validate the animation project manifest; only then enable final render and independent MP4 QC.
- The 45-minute scheduled recovery is deployed; actual enqueue/processing for the named project remains runtime-unverified.


## Telegram source-image MIME correction — 2026-12-05

- Root-cause candidate from the active project's reported error: the Telegram source downloader rejected a file solely because the HTTP response header was not `image/*`. Telegram/CDN responses can label valid binary image bytes as `application/octet-stream`; header-only validation therefore creates false non-image failures.
- Fix on branch `fix/telegram-image-content-sniffing`: identify PNG/JPEG/WebP from file signatures and accept valid image bytes regardless of a generic response content type. Reject unsupported/non-image bytes even when the HTTP header claims `image/*`.
- Added regression tests for generic binary content type with valid JPEG bytes, misleading image MIME with PDF bytes, and explicit classification of legacy non-image errors.
- The Image Agent now treats a confirmed non-image legacy Telegram file as an unusable source checkpoint and regenerates only that scene through the existing bounded QC path; network, auth and download errors still fail closed rather than silently triggering regeneration.
- This code change does not itself resume the active D1 workflow or prove any of the 48 images passed QC. After merge/deploy, resume the exact project with `/produce` (or allow its queued image workflow to retry), then verify per-scene QC and private Drive checkpoints.
- Separate remaining P0: real transparent character-rig authoring, animation manifest compilation, render and independent MP4 QC remain blocked and are not solved by this MIME fix.


## Zero-paid image-to-video implementation branch

- Google Flow remains image-generation only; the credit-consuming `gflow video` path and its CLI flags were removed.
- Added an optional ComfyUI API adapter for user-hosted open-source image-to-video workflows. No hosted inference, paid API, billing, credit use, auto-download or paid fallback.
- Requires user-provided ComfyUI endpoint, API-format workflow, installed open model and suitable GPU. This is not a claim that a free hosted GPU is available or that cinematic quality has been proven.
- Pending: CI for the adapter, user-side ComfyUI/model setup, a representative real clip, frame-by-frame identity/temporal QC, and integration into the hosted approval/render queue. The adapter alone does not unblock transparent character-rig authoring or the animation manifest.
