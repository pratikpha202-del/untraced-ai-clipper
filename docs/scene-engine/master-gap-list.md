# UNTRACED 2D Scene Engine — Master Gap List

Last updated: 2026-12-04

This is the cumulative implementation backlog. Research notes are not counted as completed engineering. A capability is marked **implemented** only after code exists; it is marked **verified** only after the relevant automated tests and rendered output have been inspected.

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
| Camera keyframe interpolation with smoothstep | Implemented | Regression tests cover interpolation and endpoint holds |
| Full-frame camera pan / zoom transform | Implemented | Regression tests cover dimensions and pixel change |
| Depth-weighted background parallax | Implemented on PR #132 branch | Normalized depth 0..1; 0 = far plane, 1 = near plane |
| Zoom-compensated parallax | Implemented on PR #132 branch | Pre-composite offset compensates the production camera's zoomed composite so final screen-space pan remains depth-weighted |
| Legacy `scale` keyframes normalized to `zoom` | Implemented on PR #132 branch | Regression test added; normalization shared by camera and background passes |
| Production-path parallax integration test | Added on PR #132 branch | Renders two frames with animated pan + zoom and measures the mid-depth marker displacement; CI pending |
| Multi-plane parallax MP4 preview | Workflow and deterministic local-asset scene added on PR #132 branch | CI encodes and uploads the MP4 plus start/middle/end frames; frame-marker QA measures far/mid/near displacement |
| Rigid head constraints | Implemented on PR #132 branch | Head raster silhouette remains rigid, translation/rotation are bounded, and torso breathing scale is not inherited |
| Deterministic idle secondary motion | Implemented on PR #132 branch | Bounded sine-wave channels for torso scale and independently layered hair rotation |
| Frame-aware blink poses | Implemented on PR #132 branch | Authored half/closed/half/open poses receive at least two frames each at the selected FPS |
| Character rim-light wrap and scene light pools | Implemented on PR #132 branch | Directional edge light is applied to isolated character layers; soft point-light pools are applied to background plates |
| Latest PR #132 CI and visual render | Pending | Do not call verified until latest-head workflows finish and output is inspected |

## Open gaps — prioritized

### P0 — Depth-aware compositing and occlusion
- Add an explicit per-layer depth/order contract instead of relying only on array draw order.
- Support foreground occluder layers that can cover characters (for example: door frames, foliage, furniture, rain-window layers).
- Define deterministic sorting and tie-breaking for equal depth.
- Add alpha-mask support for partial occlusion (character behind railing, doorway, table, etc.).
- Preserve legacy scenes that only use the existing `sprites` array and `background_layers`.

### P0 — Character anatomy and temporal stability (Gemini visual review)
- Add rigid head constraints and bounded head motion so temple/cheek geometry cannot warp through procedural deformation.
- Use separate head and hair layers; keep head scale independent of torso breathing.
- Enforce authored half-lid in-betweens with a minimum two-frame cushion at the output FPS.
- Add subtle, deterministic and bounded breathing/hair secondary motion; no unbounded random per-frame noise.
- Remove central facial seams from the source character artwork/atlas. The procedural anatomical head has no intentional center seam; imported/generated atlas art still requires asset-level review and cleanup.
- Add visual regression frames that compare face silhouette and head landmarks over a complete idle/blink cycle.

### P1 — Motivated lighting
- Add directional rim-light wrap to isolated character composites and soft point-light pools to background plates.
- Add scene-specific moon/window and practical lamp lighting presets; verify that light direction matches the scene composition.
- Add lighting tests for direction, falloff and intensity bounds. Current light pools are a stylized 2D approximation, not physically based global illumination.

### P1 — Camera and depth correctness
- Extend the production-path integration test to render far, mid and near planes together and verify their relative screen displacement.
- Inspect the uploaded multi-plane parallax MP4 and start/middle/end frames; automated marker QA checks far/mid/near displacement, but human visual inspection remains open.
- Add camera boundary / edge-fill behavior so pans and zoom-outs do not expose unintended empty borders.
- Define whether depth affects only pan or also scale, blur and atmospheric perspective; implement each as an explicit opt-in rather than silently changing existing scenes.
- Add a rendered-scene regression test for legacy camera `scale` keyframes across every render pass.

### P1 — Scene graph and transforms
- Introduce parent/child transforms for scene groups while preserving current flat-scene compatibility.
- Support transform pivots and inherited opacity/visibility for grouped assets.
- Add tests for nested translation, rotation and scale composition.

### P2 — Rendering quality and performance
- Establish explicit alpha-compositing and color-space behavior for layered assets.
- Add reusable asset caching and bounds-aware rendering for moving layers.
- Add golden-frame regression comparisons with controlled tolerances, alongside behavioral tests.
- Measure render time and memory for representative 9:16 and 16:9 scenes.

## Acceptance rule

No item moves to **verified** based on a passing helper-only unit test. It needs a production-path test and, where visual behavior matters, an inspected rendered frame or MP4. PRs stay unmerged and production stays unchanged until explicitly authorized.
