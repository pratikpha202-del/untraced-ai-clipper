# UNTRACED Gemini Visual Quality Review — Engineering Response

Date: 2026-12-04
Review verdict received: **4/10 — Needs Work**

## Confirmed source-level causes

| Review finding | Source evidence | Engineering response |
|---|---|---|
| Hard vertical facial seam | `build_rig_demo.py::paint_head` drew a dark centerline over the nose | Removed the hard line; retained a short, low-opacity off-center nose contour |
| Abrupt blink | Emotional scene changed open → half → closed in 0.08-second steps | Added 25%, 50%, 75%, and closed eyelid assets; transitions now have at least two 24-FPS frames per state |
| Head instability | Head is a separate raster layer but the emotional scene allowed unconstrained keyframe offsets/rotation | Added rigid-head translation/rotation clamps and locked the head's local scale |
| Static holds | Only a few explicit head/torso keys; little secondary motion | Added bounded deterministic torso breathing and subtle head micro-motion |
| Flat local lighting | Renderer had only a whole-frame color grade; no character-local lighting pass | Added isolated character compositing and directional, alpha-derived rim-lighting |
| Lamp does not illuminate wall | Bedroom plate contained only a small lamp halo | Added a blurred warm lamp-spill plate over the right wall/headboard |
| Flat depth | Bedroom is built from separate room, moon-city, window, and bed plates | Existing layers remain separate; camera parallax remains a distinct dependency and is not represented as full 3D depth |

## Implementation scope in this change

- Added a rigid-head constraint to the rig transform resolver. This clamps local head translation and rotation and prevents torso breathing scale from resizing the head.
- Added bounded sine-wave idle motion to selected rig parts. It is deterministic by timestamp, so rendering the same frame twice produces the same pose.
- Added four progressive eyelid assets for open/partial/half/partial/closed transitions.
- Added a directional rim-light pass that derives edge masks from the isolated character alpha channel. It supports left- and right-originating light, validated RGB/intensity/width settings, and does not globally tint the background.
- Added a warm, blurred lamp spill as a separate bedroom plate.
- Added regression tests for blink timing, rigid-head transforms, deterministic idle motion, and character-edge lighting.
- Added a 12-frame visual contact sheet to the CI preview artifact so static holds and discontinuities can be reviewed rather than relying only on MP4 metadata.

## Explicit limitations

- The engine uses raster layers, not a deformable 3D mesh or vertex-weight skinning system. The rigid-head constraint stabilizes the current 2D rig; it is not mesh re-weighting.
- Hair is currently part of the head raster artwork, not a separate animated vector layer. It is kept stable with the head; independent hair-strand motion remains a future rig-art task.
- The rim-light pass is a stylized 2D edge treatment, not physically based global illumination or a shadow solver.
- FPS performance, audio synchronization, voice acting, and dialogue lip-sync cannot be inferred from a contact sheet. They require playback/audio tests.

## Verification policy

The code and tests are not marked verified until CI runs on the final branch head, the emotional MP4 is encoded, and the contact sheet is inspected. No merge or production deployment is included in this change.
