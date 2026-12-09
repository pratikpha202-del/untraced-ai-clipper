# Current mainline audit — 2026-12-09 (after PR #260)

This section supersedes older status snapshots below where they conflict. The older entries are retained as implementation history, not as the current state.

## Verified in repository code / integration

- **Independent scene-image visual QC is wired:** Telegram's `reviewGeneratedImage()` calls the dedicated Image Worker `/inspect-scene` endpoint. The Image Worker uses Cloudflare Workers AI Moondream 3.1. Structural checks run first; the vision response is strictly parsed and confidence below 0.75 fails. If the worker binding or valid response is unavailable, the scene stays unapproved. Unit tests cover this contract. A live generated image passing QC is not yet proven.
- **Authenticated optional ComfyUI queue is merged:** PR #260 adds the D1 scene queue, atomic claims/leases, bounded retries, authenticated Cloudflare endpoints, private Drive callbacks and an outbound ComfyUI worker. Frames return as `generated_unreviewed` and still require the independent Image Worker review. A live GPU generation and full image-QC pass are not yet proven; the queue needs matching runtime secrets and a tested API workflow/model.
- **Owned story-to-animation authoring is connected to render entry points:** `render-runner/app.py` and `render-runner/github_actions_render.py` call `prepare_automatic_owned_animation()`. It compiles saved Telegram scene prompts/timing into an owned animation plan, resolves only the characters used by scenes, attaches ready private rig manifests, and authors separate procedural background plates. The explicit `quota_free_procedural` mode can build local stylized rigs without an external image provider, but its art quality is not equivalent to reference-guided anime artwork.
- **Owned renderer is the primary production renderer:** Pillow/OpenCV/FFmpeg rig rendering, camera/motion and scene assembly do not require Colab. Slideshow fallback remains disabled for production.
- **Technical final-video QC exists:** the render path checks MP4/audio integrity and technical output constraints. This is not equivalent to temporal visual QC.

## Still requiring proof or implementation

1. **Real GPU helper acceptance:** restore a compatible model, validate the API-format reference-conditioned workflow, start the authenticated Colab worker, generate a real scene frame, and verify that Moondream QC reviews it correctly. Colab helper PR #261 is optional convenience only.
2. **Character rig and scene art quality:** prove the complete Character Bible → separated assets → per-part identity QC → ready rig path with a real multi-character story. Keep procedural mode clearly labelled when it is selected.
3. **Temporal visual QC:** inspect sampled and continuous MP4 frames for identity drift, anatomy, flicker, duplicate/vanishing parts, occlusion, camera edges, motion continuity, transitions and scene-to-audio sync. Add bounded targeted scene repair/rerender; uncertain cases must go to manual review.
4. **True speech alignment and lip-sync:** verify waveform/word alignment and phoneme/viseme timing against the approved narration; do not describe amplitude-only mouth movement as phoneme-accurate lip-sync.
5. **Cross-stage recovery:** extend idempotent recovery beyond scene-image queue/checkpoints to rig generation, background authoring, animation manifest, render and final QC. Completed assets must be reused; retries must not duplicate work.
6. **Full acceptance evidence:** run a synthetic multi-scene story through the real render entry point and inspect a non-slideshow MP4 with narration. Then separately run the active horror project without changing its saved checkpoints. CI alone is not proof of a live episode.

## Simple operating rule

UNTRACED owns project state, durable checkpoints, animation compilation, rig rendering, audio assembly and final QC. Colab is an optional image-generation worker only. If it is offline, the engine must not lose work or falsely complete a GPU-dependent stage. No paid API, billing, credit fallback or R2 dependency is permitted.

---

# Follow-up status — PR #197 (2026-12-06)

PR #196 is merged to `main` as `4053ce6a609c7d95b0da09fe3ddf60345c1d7c1c`, and its deployment/CI completed successfully. This follow-up is the continuing implementation track; it does not claim that the remaining production gaps are already closed.

## Implemented in PR #197 so far
- Hardened the saved-Telegram-project compiler with strict background plate/layer structure, sprite reference/depth, camera keyframe timing, unique authored scene ID, transition, finite timing, and bounded motion-track validation.
- Motion tracks are now resolved by sprite ID/character ID and compiled into the per-sprite `keyframes` contract consumed by the owned renderer; unresolved/ambiguous targets and competing keyframe sources fail closed.
- Added regression coverage for invalid background depth, sprites with no renderable source, camera and motion keyframes beyond scene duration, non-monotonic motion, unresolved motion targets, competing motion sources, and duplicate authored scene IDs.
- CI is running; results are not yet accepted as passing until every required check completes.

## Still open in this follow-up
- Full Telegram project → complete renderer scene graph compiler, including character reference/rig registry resolution, scene action/motion, camera, depth and occlusion.
- Automatic independent background/foreground plate and occluder authoring.
- End-to-end character separation/rig creation, asset attachment and per-part identity QC.
- Actual waveform forced alignment and phoneme/viseme extraction.
- Temporal visual QC, bounded targeted repair and rerender.
- Synthetic multi-scene, non-slideshow animated MP4 + audio acceptance test.
- Live active-horror-project checkpoint and rendered-artifact verification.
- Cross-stage idempotent recovery, observability and safe asset ingestion.
- Voice cloning remains intentionally deferred to a separate PR.

**Release rule:** a passing CI run is not proof of a live story render. Visual/temporal features require an inspected render artifact; live project status requires fresh runtime evidence.

---

# UNTRACED 2D Scene Engine — Master Gap List

Last updated: 2026-12-06 (repository-wide implementation audit; consolidated integration PR)

## Current active project status — owner-supplied Telegram status

Active project: `20261206T043150Z-ik-adhuri-kahani-horor-story-492a5ae6`
Story: **Ik adhuri kahani… horror story**

Latest status supplied by the owner:
- Project status: `WORKING`.
- Scene Agent is generating one scene prompt per durable checkpoint.
- Previously saved scenes are to be reused.
- The supplied status does not expose scene totals or downstream stage counters.
- No claim is made that image QC, character rigs, animation, or final rendering have completed.
- This is a Telegram status snapshot, not a direct D1 or private Drive query.

## Repository audit — main at `74a485269b5db26ea51922d51056ed6ccefb3d04`

This audit distinguishes **code exists**, **connected to the production workflow**, and **verified by a real project render**. These are not interchangeable.

### Existing modules found in the repository

| Capability | Repository evidence | Audit classification |
|---|---|---|
| Scene prompt generation and durable checkpoints | `cloudflare/src/production.js`, `cloudflare/src/telegram.js` | Implemented; current project reports WORKING |
| Scene-image structural validation and checkpointing | `cloudflare/src/image_quality.js`, `cloudflare/src/telegram.js` | Structural checks exist; independent visual QC is disabled and now fails closed. No new image may be marked visually QC-passed until a real reviewer is connected |
| Private Drive scene-image checkpoints | `cloudflare/src/youtube_publishing.js`, `cloudflare/src/telegram.js` | Implemented in code |
| Canonical Character Bible and reference/rig generation | `render-runner/character_asset_stage.py`, `untraced_2d_engine/character_auto_generation.py` | Implemented in code; project-level completion unverified |
| 16-part rig validation and independent visual QC | `untraced_2d_engine/character_rig_qc.py`, `cloudflare/src/character_asset_qc.js`, `cloudflare/src/character_asset_storage.js` | Implemented in code |
| Owned 2D renderer, rig motion, camera, parallax, transitions and MP4 encoding | `untraced_2d_engine/`, `render-runner/app.py` | Core implemented; universal production integration unverified |
| Script parser and authored-shot-plan compiler | `untraced_2d_engine/script_to_pipeline.py`, `untraced_2d_engine/script_compiler.py` | Implemented, but not a compiler from a saved Telegram project into a complete render manifest |
| Voice/audio processing and publishing approval flows | `services/`, `cloudflare/src/telegram.js`, `render-runner/github_actions_render.py` | Modules implemented; end-to-end output quality still requires verification |
| Background scene recovery and provider cooldown handling | `cloudflare/src/index.js`, `cloudflare/src/workflow.js` | Partially implemented; not every stage has complete self-recovery |
| Character-asset private Drive download route | `/render-character-asset` in `cloudflare/src/character_asset_storage.js`, `render-runner/animation_assets.py`, `render-runner/app.py`, `render-runner/github_actions_render.py` | Integrated foundation: runner derives descriptors from ready project checkpoints, fetches and verifies SHA-256 + MIME, loads QC-passed manifest into renderer character registry, namespaces rig paths, and blocks non-ready packs; automated tests added; CI pending |
| QC-approved scene-image private download route | `/render-scene-image` in `cloudflare/src/character_asset_storage.js`, routed by `cloudflare/src/index.js` | Implemented with owner, project approval and per-scene QC checks; background authoring integration pending |

### Current scene-image provider status (PR #254 — draft, not deployed)

- Authenticated ComfyUI adapter added with reference-image signature checks, safe multipart filenames, sanitized scene prefixes, unresolved-placeholder rejection and explicit `generated_unreviewed` output.
- Production Image Worker still routes generation to Cloudflare Workers AI; no production ComfyUI endpoint/token is configured.
- Independent visual QC is intentionally fail-closed until a local vision reviewer is connected. Do not count structural-only checks as visual approval.
- No live Colab GPU generation, scene QC, animation render or final MP4 has been verified by this PR.

### Confirmed integration gaps — consolidated work scope

1. **Independent scene-image visual QC — not currently available.** The current scene review function only validates image bytes, dimensions and file size; it does not inspect character identity, anime art direction, anatomy or scene accuracy. This branch changes the behavior to fail closed: structural validation alone can no longer set `qc.status = passed`; the generated source is preserved and remains unapproved/retry-pending. The separate ComfyUI scene-image adapter in PR #254 is authenticated and zero-paid, but it is not yet wired into the production Image Worker and has no stable GPU endpoint. A real local vision reviewer, strict JSON/confidence validation, bounded targeted repair and a live GPU acceptance test remain required.
2. **Universal production animation compiler.** Existing compilers accept a generic prompt plan or a fully authored shot plan. They do not yet transform the saved Telegram project's Character Bible, scene prompts, scene timing, and QC-approved character rig manifests into a validated renderer-ready animation project.
3. **Renderer character-asset handoff — code integrated; CI/live render verification pending.** Both API and GitHub Actions render paths can now derive private asset descriptors from `production.character_assets` for character IDs referenced by authored scenes. The runner downloads each reference/rig part/manifest from authenticated `/render-character-asset`, verifies expected SHA-256 and MIME, requires a QC-passed identity-locked manifest, attaches its rig + IK chains to the renderer character registry, and namespaces every part path under `characters/{id}/`. Render-purpose downloads are blocked unless the pack checkpoint is `ready`; partial checkpoints remain available only to the resumable generation stage. Scene images use the authenticated `/render-scene-image` route with project/owner/per-scene QC checks. **Scheduled queue handoff fix:** the D1 poller now preserves `animation_project`, `animation_assets`, `animation_drive_assets`, and `character_assets` in its render payload; previously it reduced production data to scene image IDs and silently dropped the owned-render manifest. Regression tests cover this payload contract. Automated tests also cover hash mismatch, unsafe paths, manifest validation, rig attachment, partial-pack render blocking and scene QC rejection. Still pending: a universal compiler that authors scenes, timings, placements, motion and separate background plates from the saved Telegram project. Do not send private character assets to Telegram or introduce slideshow fallback.
4. **Scene/background authoring.** The compiler must provide a valid background plate and character placement/motion for each scene. It must not reuse a full scene image as a background while also overlaying the same character rig (which would duplicate the character). Missing background plates must block rendering or trigger an explicit free-only generation step.
5. **Automatic stage progression.** After scene QC and character-asset QC pass, the workflow must automatically author/validate the animation manifest, attach assets, and dispatch the owned render. The current render gate can report `animation_scene_authoring_missing`; this is a real production blocker, not a missing basic renderer.
6. **Independent final MP4 QC and repair.** A technical integrity gate is now implemented in this consolidated PR: it checks video/audio streams, duration alignment, dimensions/aspect, frame rate and five sampled frames for effectively all-black output before delivery. Still pending: independent visual review for identity drift, anatomy, motion continuity, flicker, occlusion, camera, narration timing and lip-sync; targeted scene repair/rerender within bounded attempts; keep final user approval separate.
7. **Production observability and quota health.** Extend the existing single Telegram progress message with scene-level reference generation, image QC, Drive checkpoint, character reference/rig part, animation manifest, render and final QC counters. Expose provider cooldown, known quota limits, reset policy, and whether remaining quota is actually available; never invent a live balance.
8. **Cross-stage self-recovery.** Extend the existing Supervisor beyond scene generation so safe stale checkpoints in image QC, character asset generation, manifest authoring, rendering and final QC can resume idempotently. Preserve completed assets, avoid duplicate work, and escalate uncertain visual defects to manual review.

### Consolidated PR acceptance gates

- Keep the active Scene Agent project and its saved checkpoints untouched while implementing the reusable engine.
- Reuse existing modules; do not rebuild working QC, character-rig, voice, or renderer components.
- All new stages must be checkpointed, idempotent, free-only, and safe to resume.
- All renderer asset paths and background plates must validate before render dispatch.
- Slideshow fallback stays disabled for production.
- CI must pass for Cloudflare Worker, Python, 2D engine, render-runner and integration tests.
- At least one synthetic end-to-end fixture must compile a multi-scene project, resolve rig/background assets, render a non-slideshow MP4, and pass automated MP4/audio checks.
- A successful CI run is not proof that the live horror project completed. Only a fresh Telegram/D1 project status and a real rendered artifact can prove that.
- No paid APIs, billing activation, credits or paid fallback.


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


## UNTRACED 2D Anime Production Standard — 2026-12-06

This is the required end-to-end visual pipeline for every approved story. The target is a genuinely animated, hand-drawn 2D anime film/video—not a sequence of still images with audio.

### Canonical workflow and gates

1. **Topic → Script → user approval.** The approved script is immutable input for downstream stages. Any user-requested script revision creates a new revision and invalidates only dependent downstream checkpoints.
2. **Deterministic Script → Scene Extraction.** Parse explicit screenplay headings (Scene N, INT./EXT., Hindi scene headings) locally first. For continuous narration, group complete sentences into bounded narration beats using the audio runtime estimate. Persist the extracted scene list, heading, source narration text, extraction method and script revision before calling Gemini/Groq. AI may enrich ambiguous scene semantics, but must not be required to preserve the deterministic extraction checkpoint.
3. **Character Bible + voice identity.** Lock character IDs, face/eye/hair design, skin tone, body proportions, costume, palette, accessories, personality and distinct voice identity. Recurring characters must reuse canonical references and rig assets across scenes/episodes.
4. **Scene direction + 2D keyframe generation.** Generate one scene-specific visual brief and premium hand-drawn 2D anime keyframe per extracted scene. Keep foreground, character action, environment and lighting readable; use canonical character references. Images are visual source art/keyframes for the animation pipeline, never final slideshow frames.
5. **Independent 2D Image QC.** Verify 2D anime art direction (reject photorealism, 3D CGI, flat clip-art/cutout and mixed styles), character identity, outfit/palette, anatomy, pose, action/location, composition and text/watermark defects. Reuse passed image bytes; retry only failed scenes with targeted corrections. Uncertain results fail closed/manual review.
6. **Character art separation + rig authoring.** Produce transparent, separately validated head, torso, upper/lower arms, hands, upper/lower legs, feet and expression/mouth assets. Generate a canonical assembled preview and a machine-readable rig manifest. Never treat a flattened full-scene image as a character rig.
7. **Background plate authoring.** Build independent illustrated background plates with foreground/midground/background depth layers and occluders. Keep characters out of background plates to avoid duplicated character overlays. Every scene must resolve a valid background and any required foreground occluders.
8. **Universal scene-to-animation compiler.** Convert extracted scenes, character IDs, QC-approved keyframes, rig manifests and background plates into renderer-ready scene graphs. Each scene must carry duration, action/acting beats, character placement, sprite/rig references, motion tracks, expression/viseme tracks, camera keyframes, depth/order/occlusion, lighting/effects and transition instructions. Reject unresolved asset IDs, missing layers, invalid timings and unsupported animation instructions before render dispatch.
9. **Real 2D animation.** Animate the rigged artwork with body acting, head/eye/blink/mouth expressions, arm/hand/leg motion, bounded secondary motion, camera pan/zoom, depth parallax, motivated lighting, foreground occlusion and transitions. A scene image may guide appearance but must not be substituted for motion.
10. **Narration/audio synchronization.** Align scene boundaries to the actual narration waveform/timestamps, not only proportional word counts. Keep original approved narration unchanged. Time character dialogue, mouth visemes/phonemes, reactions, ambience, SFX, music and silence beats against the audio timeline. Amplitude-only mouth movement is not phoneme-accurate lip-sync.
11. **Render + independent final QC.** Render the authored animation at supported aspect ratios and frame rate. Check technical MP4/audio integrity plus sampled-frame and temporal visual quality: identity drift, anatomy, flicker, duplicate/vanishing parts, motion continuity, occlusion, camera edges, scene transitions, narration timing and lip-sync. Repair only failed scenes within bounded attempts; otherwise require manual review.
12. **Final user approval.** Deliver the actual rendered video for approval only after all required gates pass. A preview or test render is not final acceptance.

### Current PR #196 branch status (not merged/deployed)

- **Implemented in branch:** deterministic, provider-independent extraction of explicit screenplay headings and sentence-safe narration beats; extraction is checkpointed before Gemini/Groq scene-prompt generation and reused on resume. Scene prompts use the saved extracted narration beat rather than re-splitting the whole script for each prompt.
- **Implemented in branch:** scene image QC prompt now explicitly rejects non-2D styles (photorealism, 3D CGI, flat clip-art/cutout, mixed styles) and treats keyframes as animation source art rather than slideshow frames.
- **Implemented in branch:** Flow manifest now declares the owned 2D anime render contract, required per-scene animation assets and slideshow_fallback=false.
- **Implemented in branch; automated verification pending:** a reference-only Character Agent stage now runs after the Character Bible and before Scene Agent. It generates one canonical reference PNG per character, normalizes it below FLUX.2 Klein's 512px input limit, verifies SHA-256 on resume, checkpoints each file to private Drive, and exposes a dedicated GitHub Actions workflow with retryable completion/failure events. The Master Agent plan and Telegram Durable Workflow wait for every reference checkpoint before scene prompts begin.
- **Implemented in branch; automated verification pending:** scene-image generation now resolves the relevant compact character reference previews from private Drive and sends up to four reference images to FLUX.2 Klein; the Image Worker validates each PNG and uses multipart input_image_0 through input_image_3. Scenes with unresolved Character Bible IDs, missing reference checkpoints or more than four characters fail closed rather than silently generating unconditioned art. Rig parts remain deferred until scene-image QC passes and reuse the saved canonical reference.
- **Previously implemented in branch:** scene-image QC/checkpointing, private Drive image/rig asset paths, separated 16-part character rig generation and QC, owned 2D renderer primitives, technical final MP4 QC.
- **Not yet implemented end-to-end:** automatic generation of all scene backgrounds and scene graphs from the Telegram project; automatic universal compiler handoff of every approved scene/rig/background into renderer-ready motion tracks; real waveform/phoneme/viseme alignment; final temporal visual QC and targeted automatic repair. These remain P0 blockers and must not be described as complete.
- **Not verified:** live Ik adhuri kahani horror story image/animation/render completion. Repository tests do not prove the current project's D1 checkpoints or a real final MP4.

### Mandatory release acceptance

- Extraction checkpoint exists before any provider-dependent stage and survives provider cooldown/retry.
- Every scene has one approved 2D anime keyframe and independent image QC pass.
- Every visible character resolves to canonical references and QC-approved transparent rig assets; every scene resolves its background layers and depth/occlusion contract.
- The compiler produces a complete renderer-ready animation project with non-empty authored motion for scenes requiring character/camera action; static images are not silently accepted as animation.
- Audio duration and scene timeline match; dialogue/viseme tracks are validated where speaking characters appear.
- Owned renderer produces a real animated MP4; slideshow fallback remains disabled for production.
- Technical MP4 QC and independent sampled-frame/temporal visual QC pass; user approval remains the final gate.
- All work remains checkpointed, idempotent, resumable, private-Drive-backed where required, and free-only. No paid APIs, paid fallbacks, or billing activation.

Last updated: 2026-12-06 (2D Anime Production Standard + script extraction implementation)

### Additional P0 integration findings from the code audit

- **Reference-first character continuity — wired in PR #196; CI/live validation pending:** the dedicated canonical-reference stage now runs between Character Bible and Scene Agent, persists a full-resolution canonical PNG plus a compact scene-input preview per character in private Drive, and gates downstream scene prompts. Scene-image generation loads those private references and uses FLUX.2 Klein's documented multi-reference input (up to four compact previews). Full transparent rig generation remains after scene-image QC and reuses the canonical references. Do not mark this production-ready until CI passes and a live project confirms reference checkpoints and generated scene-image QC.
- **Audio timing is still an estimate:** allocateSceneTimings distributes the full narration duration by each scene's narration word count. It does not yet align exact word/dialogue boundaries to waveform timestamps or phonemes/visemes. Keep the estimate as a fallback only; production approval must require actual audio alignment for dialogue/lip-sync scenes.
- **The universal compiler is not yet connected:** script_compiler.py compiles an already-authored plan that must supply backgrounds and visual sprites. It is not yet building that plan automatically from the Telegram D1 scene extraction, approved keyframes, private Drive character assets and generated background plates. This handoff remains a hard render blocker.
- **Do not confuse image-style prompt with a verified output:** FLUX.1 schnell is instructed to generate hand-drawn 2D anime keyframes and Gemini QC now checks that art direction. Only a passed visual QC checkpoint proves a particular image is accepted as 2D anime.



## Reusable sprite animation + free asset ingestion — 2026-12-06

- **Implemented in PR #196 branch:** deterministic transparent PNG sequence playback in the owned renderer via sprite.animation (source FPS, start_time, loop/hold). Explicit expression state tracks retain precedence. All frame paths continue through the project-root path guard.
- **Tests added:** source-FPS timing, loop and hold behavior, start offsets, invalid manifests, renderer pixel-change integration and path traversal rejection. CI must pass before this is marked verified.
- **Already present and reused rather than duplicated:** native cinematic camera keyframes, depth-aware background parallax, rig idle motion for subtle breathing/secondary motion, phoneme-to-viseme timeline conversion, dialogue/subtitle rendering, rain/snow/lightning/glow effects and license-aware local asset catalog.
- **Documented:** candidate free/open-source sources (OpenGameArt, itch.io, Pixabay, Mixkit, OpenToonz, Tahoma2D, Krita and Blender Open Movies), accepted PNG/sprite-sheet formats and provenance requirements. Individual asset licenses must be checked; no source is universally free or automatically safe for commercial reuse.
- **Not implemented by this change:** automatic external asset scraping/downloading, arbitrary MP4 chroma-key/alpha overlay ingestion, expression-sheet auto-authoring, phoneme extraction/forced alignment, background/occluder generation, universal Telegram-to-render compiler and temporal visual QC. Existing phoneme-to-viseme support consumes timed phoneme events; it does not itself generate them.
- **Production status:** this is a reusable renderer capability, not proof that the active horror story has rendered. End-to-end multi-scene MP4, audio mux and visual/temporal QC remain mandatory.

Last updated: 2026-12-06 (sprite-sequence renderer integration + free asset pipeline)

## 2026-12-06 consolidated follow-up — aligned audio + free asset bundles

- Added strict word-level forced-alignment timing support to cloudflare/src/production.js. If word timestamps are supplied, scene narration must match the aligned transcript in order; invalid, overlapping or unmatched alignment fails closed. Estimated narration-weighted timing remains explicitly labelled estimated_narration_weighted when no alignment data is supplied. This is not itself a forced-alignment provider; upstream word timestamps still need to be generated.
- Added regression tests for exact aligned boundaries, mismatch rejection, invalid/overlapping timestamps, explicit silent intervals and manifest timing-source selection.
- Added deterministic sprite-sheet grid playback to the owned renderer. A scene sprite can now declare sprite_sheet with asset, rows, columns, frame_count, fps, start_time, loop and row_major/column_major order. PNG sequences remain supported.
- Added named character animation clip lookup from the character registry (`animation_clips`), so imported packs can expose idle/walk/run/talk/jump clips as PNG sequences or sprite-sheet grids and scenes select them by clip name. This is for non-rig sprite characters; modular rig packs still require rig-part mapping and identity QC.
- The renderer already supports multiple transparent background_layers with depth-aware parallax, independent motion and alpha compositing. Documentation now includes a standard layered sky/buildings/road manifest example.
- Expanded free asset discovery guidance with Kenney, itch.io, OpenGameArt, CraftPix, GameArt2D, Freepik and Vecteezy. These are candidate sources only; each pack must pass exact license, attribution, checksum, path and 2D-style review before use. No automatic scraping or unreviewed downloads.
- Added bundle manifest requirements and sprite-sheet examples to docs/scene-engine/free-asset-and-animation-pipeline.md.

### Still not complete after this follow-up

- No automatic asset download/scrape or automatic license adjudication.
- No complete Telegram-project to universal animation scene-graph compiler.
- No generated/segmented scene-specific background plates and occluder masks from the current horror story.
- No forced-alignment provider/extractor or phoneme extraction; the new code consumes supplied word-level timestamps only.
- No full temporal visual QC / bounded visual repair loop.
- No verified real-project end-to-end horror episode render. CI and synthetic renderer tests are not proof of live episode completion.



# Integrated PR #280 — execution checklist (2026-12-09)

This checklist is part of the single Colab-only production integration PR. Do not defer these items to a later planning pass. Each item must be marked complete only with code + focused tests; live/runtime-only acceptance must remain explicitly pending until a real Colab T4 run or inspected render artifact exists.

## P0 implementation gates

- [ ] **Colab GPU worker:** validate checkpoint download integrity and license metadata; validate ComfyUI API workflow against installed node schema; authenticated loopback-only worker startup/health/queue; bounded retries and clean shutdown; fail closed when GPU/model/VRAM is unavailable. Never claim CI proves a live T4 run.
- [ ] **Character Bible → canonical reference → separated rig:** enforce stable character IDs and appearance locks; generate transparent parts and assembled preview; validate anatomy, identity, alpha bounds, part coverage and manifest hashes; QC failure regenerates only failed assets; manual review on uncertainty.
- [ ] **Universal Telegram-project compiler:** compile immutable approved script/scene checkpoints, character references, QC-passed rigs, scene keyframes, timing, background layers, placements, action/motion, camera, depth/occlusion, expressions/visemes and transitions into a versioned renderer-ready manifest. Reject unresolved references, missing plates, invalid durations and empty required motion.
- [ ] **Background and scene authoring:** independently author background/midground/foreground/occluder layers; never use a full scene image behind the same rigged character; validate layer geometry and per-scene coverage.
- [ ] **Automatic stage progression:** after scene-image and rig QC, idempotently compile/validate the manifest, attach verified private Drive assets, enqueue owned render and advance one stage at a time. Preserve completed checkpoints and prevent duplicate dispatch.
- [ ] **True narration alignment:** consume or produce word timestamps from approved narration; derive dialogue boundaries and phoneme/viseme events; validate timeline coverage, overlaps and speaker-to-character mapping. Amplitude-only mouth movement must remain labelled approximate.
- [ ] **Temporal final-video QC:** sample frames across the full timeline and inspect identity, anatomy, flicker, missing/duplicated parts, occlusion, camera edges, motion continuity, transitions and audio sync; bounded targeted scene repair/rerender; uncertain defects route to manual review.
- [ ] **Cross-stage recovery and observability:** durable idempotency keys/checkpoints for reference, rig, background, manifest, render and final QC; single Telegram status message with stage-specific counters, stale-stage detection, retries and truthful provider quota/cooldown reporting.
- [ ] **Synthetic acceptance:** multi-character, multi-scene fixture through the real render entry point; inspect a genuinely animated (not slideshow) MP4 with narration; pass technical and temporal QC. Then separately verify the active horror project without modifying its approved 69 scene checkpoints.

## Release evidence rules

- CI pass proves tested code contracts only; it does not prove Colab GPU startup, VRAM fit, actual image quality, private Drive access, current project queue progress or a final episode.
- No paid API, paid fallback, billing activation, R2, public ComfyUI endpoint or slideshow fallback.
- No merge/deploy until latest-head required CI is green and the final diff is inspected. Live Colab/render acceptance remains a separately recorded gate.
- Active project `20261206T043150Z-ik-adhuri-kahani-horor-story-492a5ae6`: preserve all existing approved scene checkpoints; never re-run/regenerate them as part of synthetic tests.


## PR #280 implementation progress — 2026-12-09 (latest branch audit)

The following are code changes in this PR, not live-production acceptance claims:

- **Colab-only runtime guard:** the Telegram ComfyUI queue label/provider now identifies Google Colab; CI rejects legacy GPU runtime references and a regression test checks the queue label and removed artifacts.
- **Final-video temporal motion screen:** the technical QC samples nine points across the MP4, compares adjacent normalized frames, and reports a possible freeze/static hold when almost all sampled pairs are near-identical. It explicitly keeps semantic vision review required; this screen cannot prove character identity, anatomy, lip-sync or artistic quality.
- **Rig-compatible phoneme timing:** timed phoneme events are now mapped against the selected character's actual mouth-part state names. Phoneme lip-sync requires an explicit character ID and a declared mouth rig part; incompatible state mappings fail closed instead of crashing later in frame rendering or silently selecting invalid artwork.
- **Existing event-driven continuation confirmed in source:** character-rig-ready events call the approved render continuation with the saved callback reference, with duplicate-render status guards and a recoverable notification if the callback reference is missing. This is code-path evidence only; the active horror project's real event/queue handoff still needs runtime verification.
- **Existing compiler path confirmed in source:** API and GitHub Actions render entry points call the automatic owned-animation authoring path when enabled; it compiles saved scene checkpoints, attaches ready private rig manifests and creates separate procedural background plates. The real active-project render and a multi-character synthetic MP4 still need inspection.

### Remaining acceptance gaps (do not mark complete)

- Local Montreal Forced Aligner adapter exists, but automatic alignment is not yet wired to narration generation/render dispatch; supported Hindi/Marathi/English acoustic models and dictionaries are not bundled or proven. The amplitude-based lip movement remains approximate unless valid phoneme events are supplied.
- Semantic temporal review of sampled MP4 frames (identity drift, anatomy, occlusion, flicker, camera-edge defects, transitions and scene/audio sync) and bounded targeted scene repair are not implemented by the pixel-change screen.
- Separate foreground/background/occluder authoring is only partially covered by procedural background plates; no automatic character-aware occluder-mask authoring is proven.
- Cross-stage recovery still needs a complete fault-injection acceptance suite spanning canonical reference, rig part generation/QC, background plates, manifest, render, final QC and Drive checkpoint reuse.
- No real Colab T4 startup, authenticated ComfyUI queue, reference-conditioned frame, independent vision QC pass or final horror MP4 has been proven by CI.

Latest branch head at this audit: `161e2edadd528323e00ffc32f883ad2b68cdf367`. The workflow results for the preceding code commit are still being checked; the notebook regression assertion was corrected after CI exposed a case-normalization mismatch. Do not merge until the latest head has fresh green required checks and the final diff has been reviewed.


## Daily India trends → approved scripts → morning publishing pipeline (new P0 product requirement — 2026-12-09)

This is a reusable daily editorial and publishing workflow, not a one-off research task. It must run alongside production hardening and must not silently block the active episode.

### Required daily workflow

1. **Scheduled India trend scan:** run every day on an India-local schedule (Asia/Kolkata). Collect current India-wide trending topics from multiple available, free sources; record source URLs, observed timestamps, trend signals and evidence. Distinguish verified trends from editorial suggestions, detect duplicates and stale items, and never fabricate trend rank or search volume.
2. **Ranked Top 5:** produce exactly five eligible topic candidates when source evidence supports five; otherwise report fewer and explain the evidence gap. Rank using freshness, cross-source momentum, audience relevance, explainability, visual/story potential and suitability for UNTRACED formats. Include a concise rationale and source links for each topic.
3. **Five script drafts for approval:** prepare a complete draft for each shortlisted topic, with a strong opening hook, factual claims tied to sources, narrative structure, proposed duration, title, thumbnail concept and 1–2 Shorts/Reels angles. Support Hindi, Marathi and English. Clearly flag uncertainty and sensitive/current claims for fact-checking.
4. **Human approval gate:** deliver the Top 5 and their scripts in the existing Telegram approval workflow. Record approval/rejection per topic and revision feedback. No topic may enter production or publishing without explicit approval; never infer approval from silence.
5. **Production scheduling:** queue the selected approved topic(s) for the overnight production window, preserving durable checkpoints and reusing completed assets. Prioritize one complete long-form video plus 1–2 vertical Shorts/Reels derived from the approved story; do not create a slideshow fallback.
6. **Morning delivery and publishing:** target a configurable morning publish time in Asia/Kolkata. Run final technical and visual QC, then deliver separate long-video and Shorts/Reels previews for approval. Publish to connected YouTube, Instagram and Facebook destinations only after the required final approval and platform checks. If a preview is rejected, capture the reason and regenerate the affected outputs without losing approved script/assets.
7. **Daily report and recovery:** report scan time, source coverage, Top 5, script approval state, production stage, QC state, scheduled/published URLs, failures and next retry. Use idempotent daily run IDs, durable checkpoints, bounded retries and a single editable Telegram status message. Never claim a morning publish if generation, approval or platform publishing did not complete.

### Acceptance gates

- Free-only sources and tools by default; no paid trend APIs or paid production fallback.
- Timezone is explicitly Asia/Kolkata; scan, approval cutoff, overnight production and morning publish time are configurable.
- Source provenance and observed timestamps are retained for every trend and factual script claim.
- Top 5 ranking is evidence-based and reproducible; fewer than five is allowed only with an explicit source-coverage explanation.
- Every script has an explicit pending/approved/rejected/revision state; production is blocked until approval.
- Long-form and vertical previews are separate approval artifacts; publication is gated on final approval.
- Scheduler/recovery tests cover missed scans, stale trends, provider outages, late approvals, duplicate runs and failed publishing.
- This requirement is added to PR #280's implementation scope; it is not yet implemented or live-verified merely by being documented.


## Daily India trends → script approval — implementation progress (2026-12-09)

### Implemented in PR #280 branch; CI/live verification pending

- Added a free Google Trends Trending Now RSS adapter for India (geo=IN) with observed/source timestamps, displayed traffic label, related headline URLs, deduplication and evidence-backed ranking. It returns fewer than five rather than inventing missing topics.
- Added a Cloudflare scheduled trigger path after 06:00 Asia/Kolkata, with a D1 daily-run ledger, overlap protection, and bounded retries for failed/abandoned scans.
- Added an admin /trends command for an on-demand scan.
- For each available Top 5 topic, the Worker creates an eight-minute Hindi script draft using the existing free-provider rotation, attaches trend provenance to the project, and sends the existing Approve / Regenerate / Reject controls in Telegram.
- Trend scripts remain awaiting_approval; no project enters production until the user explicitly approves its script. Approval uses the existing production workflow; rejection does not queue production.
- Added Cloudflare adapter tests for RSS parsing, traffic suffixes, timestamps, provenance, deduplication, partial results and HTTP failures; added a D1 migration for the daily run ledger.

### Still open before calling the complete daily publishing pipeline done

- Only Google Trends RSS is currently wired as a live trend source. Multi-source corroboration, source coverage reporting beyond that feed, richer fact-check research, and trend lifecycle/velocity history remain open.
- The current scheduled scan prepares script drafts; it does not yet guarantee that a video finishes overnight, passes final visual QC, receives final video approval, and publishes at a configured morning time.
- Morning long-form + 1–2 Shorts/Reels scheduling, separate final preview approvals, platform readiness checks, publish retries and a daily published-URL report remain open.
- A successful code test does not prove the deployed Worker cron, D1 migration, admin Telegram delivery or live Google Trends feed. Verify after deployment before claiming the daily scan is live.
