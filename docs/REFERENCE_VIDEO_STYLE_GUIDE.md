# UNTRACED Reference-Driven Anime Style Guide

This guide records the two user-supplied videos reviewed on 2026-12-04. The original uploads remain the source references in the conversation; this repository stores their analyzed production targets, not copies of the copyrighted video files.

## Reference A — cinematic horror anime
- Source: user upload `1795956878925887.mp4`
- Measured media: 140.87 s, 910x512, 30 fps, H.264 video, AAC stereo 44.1 kHz.
- Visual target observed: dark, desaturated blue-green palette; strong warm practical-light contrast; textured old interiors and rainy exterior establishing shots; controlled pools of light; deep shadows; cinematic wides, medium shots and expressive close-ups.
- Acting target: readable fear, shock, hesitation, dread and distress through eyes, brows, mouth, shoulders, hands and posture; reactions should change with the dialogue/action rather than repeat a generic idle.
- Camera/editing target: establishing shot -> environmental detail -> character close-up -> reaction/over-shoulder/two-shot -> suspense reveal. Use deliberate shot sizes and motivated transitions.
- Atmosphere target: rain, haze/dust, room tone, phone/door/footstep Foley and restrained suspense score. Sound must be timed to visible events.
- Continuity target: same face, hair, clothing, body proportions and prop placement across shots; no identity drift.

## Reference B — romantic anime story
- Source: user upload `1795964796687239.mov`
- Measured media: 48.08 s, 480x854, 24 fps, H.264 video, AAC stereo 44.1 kHz.
- Visual target observed: vertical 9:16 composition; clean anime character linework; cool moonlit blue night interiors balanced with warm amber practical light; soft bokeh and restrained highlights.
- Acting target: gentle eye movement, subtle smiles, shy glances, concern/sadness and emotional close-ups; expressions must be tied to the exact story beat.
- Camera/editing target: wide/medium character setups, close-ups, extreme close-ups for emotional beats, insert shots (phone/hand), and alternating character reaction shots. Preserve screen direction and eyelines.
- Continuity target: Arya/Shanaya character identity, hair, outfit, face shape, proportions and voice identity must remain locked across shots and episodes.

## Shared UNTRACED requirements
1. Keep the full user script and every dialogue line verbatim. Scene/shot splitting is internal metadata only.
2. Use persistent character IDs and approved visual references. Never merge different characters' reference sets.
3. Plan each shot with setting, action, emotion, camera size/movement, lighting, ambience, dialogue and timing.
4. Animate character performance, not only camera movement over a still image. Include eye direction, blinks, brows, mouth shapes, head/torso/hand motion and reaction timing where supported by the assets/rig.
5. Match sound to the scene: dialogue, ambience, Foley, effects and music; maintain dialogue intelligibility and frame-accurate synchronization.
6. Maintain continuity across cuts: eyelines, screen direction, props, lighting, weather, character scale and position.
7. Review an actual MP4 for motion, acting, identity, anatomy, camera, lighting, continuity and audio before calling it approved.

## Implementation truth / current limits
This file is a saved reference specification, not a claim that the renderer already matches either reference. The current owned Pillow/FFmpeg renderer can produce deterministic layered-rig motion, keyframed transforms, expression states, simple parallax/weather/glow and MP4 output. It is not yet a high-fidelity anime generator: it does not create reference-quality character artwork, full natural acting, robust multi-character identity consistency, phoneme-level lip-sync or complete cinematic sound design by itself.

The next implementation must turn these targets into renderable project settings and scene/shot controls, then produce a new MP4 for human review. Do not mark the reference-style demo complete until that MP4 has been rendered and inspected.
