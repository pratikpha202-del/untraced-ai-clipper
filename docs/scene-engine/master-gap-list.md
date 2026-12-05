# UNTRACED 2D Scene Engine — Master Gap List

Last updated: 2026-12-05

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
