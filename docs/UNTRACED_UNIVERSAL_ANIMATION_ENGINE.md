# UNTRACED Universal 2D Animation Engine

## Product goal

A user supplies a new script. UNTRACED converts it into a scene plan, preserves recurring
character identity, generates motion-led 2D anime-style shots, and assembles the result
with dialogue, sound and editing. The output must not be a still-image slideshow or a
few procedural blinks presented as finished animation.

The six Gemini reference clips define the visual target: consistent anime character design,
expressive facial acting, natural body motion, subtle secondary motion, cinematic camera
movement, lighting and scene continuity. Gemini's report describes visible qualities; it
does not reveal the hidden model or production method.

## Architecture

1. Script understanding: preserve the original script and dialogue; build a beat-by-beat
   plan with setting, characters, action, emotion, camera, timing and transitions. Flag
   ambiguous beats for review instead of inventing story facts.
2. Character Bible / identity lock: assign stable IDs; store approved front/side/three-quarter
   references, face/hair/clothing descriptions, palette and continuity notes. Reuse those
   references in every shot featuring the character.
3. Motion generation: compile provider-neutral prompts. Prefer reference-to-video generation
   for natural acting and temporal in-betweens. Keep the local rig renderer for deterministic
   overlays, reusable simple motions and fallback shots—not as a substitute for generative acting.
4. Continuity and editing: generate short shots within provider limits, review them, then
   assemble. Match action, eyelines, screen direction, lighting and camera between shots.
   Add TTS, lip-sync, ambience, music and captions after scene approval.
5. Independent quality review: inspect actual video for motion, anatomy, facial acting,
   identity drift, lip-sync, camera, lighting, continuity and audio. Block export on critical failures.

## Current implementation status

- Existing Pillow/OpenCV/FFmpeg renderer: useful deterministic backend, not target-quality
  generative animation.
- services/studio_project.py: basic narration-beat image prompts, not a full shot planner.
- services/animation_pipeline.py: validates structured scene plans and compiles prompts
  with recurring-character reference locks.
- Provider adapters now exist for Veo 3.1 subject-reference shots and Gemini Omni 1.2 Flash image/video-reference shots; neither is wired into the app queue yet.
- No end-to-end reference-to-video job has been run from this repository.
- PR #108 remains a prototype branch and is not the final engine.

## Provider research checked 2026-12-03

Google's current Gemini API video documentation reports that old Veo 3.1 Preview Gemini
API model IDs were shut down on 2026-10-22. Do not build against those retired preview IDs.

Google Cloud Gemini Enterprise Agent Platform documents GA Veo 3.1 models:
veo-3.1-generate-001 and veo-3.1-fast-generate-001. Its reference-to-video workflow
accepts up to three subject images for one subject, supports 9:16 and 16:9, and reference
image generation is 8 seconds. This is a separate integration path from a simple Gemini
API key and has regional availability, quota and fixed-quota constraints.

Before implementing the adapter:
- Confirm Google Cloud project, billing/quota eligibility and supported region.
- Confirm secure service authentication and output storage.
- Implement long-running operation polling, cancellation, retries, timeout and cost guard.
- Never claim Google Flow has a public API unless an official supported API is verified.
- Keep a provider interface so another approved video-generation provider can be added.

Official references:
- https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/veo/3-1-generate
- https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/video/generate-videos-from-references
- https://ai.google.dev/gemini-api/docs/video

## Acceptance tests

A new script must produce a reviewed multi-scene plan with stable character IDs.
Every recurring character must reuse approved identity references in each relevant shot.
Generated clips must contain requested physical action and emotional acting, not merely
camera movement over a still. Final video must pass motion, identity, audio and continuity
review before it is marked complete. No target-quality claim until a representative
multi-scene episode passes and the user can inspect the actual MP4.


## First hosted video provider adapter

`services/veo_video_provider.py` adds a provider adapter for the documented
Vertex AI Veo 3.1 GA reference-to-video REST endpoint. It uses Google Cloud
Application Default Credentials / workload identity (OAuth bearer token), not
`GOOGLE_API_KEY` or a Gemini Developer API key.

Configuration:
- `GOOGLE_CLOUD_PROJECT`: Google Cloud project ID.
- `UNTRACED_VIDEO_OUTPUT_GCS_URI`: private output bucket/prefix, e.g.
  `gs://your-private-bucket/untraced/`.
- Optional model: `veo-3.1-fast-generate-001` (default) or
  `veo-3.1-generate-001`.
- Location defaults to `us-central1`, matching the documented REST endpoint.

The adapter submits one 8-second 9:16/16:9 shot, polls the long-running operation,
and returns the resulting private `gs://` MP4 URI. It does not yet download that
object, upload local reference assets, orchestrate multiple scenes, or call Veo
automatically from the Studio UI/queue. Those are separate integration steps.

Important identity constraint: Veo reference-to-video accepts up to three subject
images for ONE subject. Do not combine reference images belonging to multiple
characters into one subject-reference list. Multi-character shots need a planned
composition/shot strategy and visual QA; the current adapter intentionally accepts
only one subject's reference set per shot. Provider tests use mocked HTTP responses;
they do not incur generation charges and do not prove project quota or credentials.


## Second hosted video provider: Gemini Omni 1.2 Flash

`services/gemini_omni_video_provider.py` adds a second provider adapter using
the Vertex AI global Interactions API and Google Cloud ADC/workload identity.
Unlike the Veo subject-reference adapter, it accepts image and video reference
assets as Cloud Storage URIs and supports documented 3–15 second outputs.
The request uses `gemini-omni-1.2-flash`, asynchronous background generation,
and a private GCS output URI.

Configuration:
- `GOOGLE_CLOUD_PROJECT`: Google Cloud project ID.
- `UNTRACED_VIDEO_OUTPUT_GCS_URI`: private GCS output prefix.
- Input reference assets must already be in a GCS bucket readable by the
  configured workload identity. Supported MIME types are validated in code.

The provider's reference assets are contextual inputs, not a guarantee of exact
character identity or style reproduction. The six reference clips still need
to be tested as style/continuity inputs against generated output. No live
Gemini Omni request has been submitted from this repository, and the adapter
does not upload assets, download output, orchestrate scenes, or integrate with
the Studio queue. Mocked tests validate request construction only.

Official documentation (checked 2026-12-03):
- https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/video/generate-videos-from-references


## Non-negotiable cost policy: zero-paid default

UNTRACED must not depend on paid APIs, subscriptions, prepaid credits or
per-generation charges to create its normal videos. This is a product requirement,
not a temporary preference.

Routing order:
1. Use the UNTRACED-owned local/open-source generation and rendering path first.
2. Use genuinely free providers only when their current free access, quotas and
   terms are verified; treat free-tier limits as variable, not guaranteed.
3. If a free provider is unavailable, rate-limited or cannot meet the quality bar,
   fall back to UNTRACED's own generation pipeline and local rendering rather
   than silently switching to a paid endpoint.
4. Never purchase credits, enable paid billing, or submit a chargeable generation
   request without the user's explicit approval.

Paid provider adapters (including hosted Veo/Gemini Omni paths) are not part
of the UNTRACED production workflow and must never be invoked. Do not add an
opt-in switch, billing activation, paid credit use or automatic paid fallback.
If no free/local route is available, stop with a clear setup limitation.

The owned engine roadmap must therefore prioritize open-source/local models,
reusable character assets, procedural animation, scene compositing, motion
synthesis, audio/lip-sync and FFmpeg assembly. The app should disclose compute
requirements and use available local/free compute; it must not promise unlimited
high-quality video generation at zero cost. Quality checks remain mandatory:
if the local result is not good enough, mark it for improvement/review rather
than disguising a still-image slideshow as completed animation.

Any future provider router must enforce this policy in code, not only in
documentation: default mode is `free_only`, remote paid providers are excluded,
and paid calls require a separate explicit opt-in that is not enabled by default.


## Zero-paid policy enforcement (code, not documentation only)

Implemented on the current feature branch:
- `services/video_provider_router.py` provides a fail-closed `free_only` router.
- Owned/local providers are selected before explicitly verified-free providers.
- Paid providers are excluded from automatic discovery and cannot be selected by name.
- If no local or verified-free provider is available, routing stops with a clear error; it never falls back to a paid service.
- Veo and Gemini Omni adapters now reject `submit()` by default unless a caller explicitly constructs them with `allow_paid_generation=True`. Normal app code must not set this flag; tests use it only to validate mocked request construction.
- Regression tests verify that default paid adapter calls do not send network requests and that router selection never chooses paid providers.

This is a safety gate, not a finished local generative video model. The current FFmpeg renderer is still a slideshow renderer; the 2D rig is a deterministic prototype. The next engineering milestone is an owned script-to-motion scene renderer that produces actual animated frames and assembles them on the existing self-hosted render runner. No paid cloud generation is required or invoked by this work.

- `services/local_2d_video_provider.py` wraps the owned `untraced_2d_engine`: it renders frame sequences and encodes MP4 with FFmpeg, with no hosted generation API.
- `build_free_only_router()` now creates this local provider automatically when no local provider is supplied, making the owned engine the first/default route.
- The local provider consumes a project JSON plus its local image/rig/audio assets; it does not invent character artwork from a script. Script-to-art/rig authoring and higher-quality automatic motion remain separate development work.


## Owned script-to-motion director (implementation milestone)

The feature branch now includes `services/procedural_scene_director.py`. It
validates the already-approved scene plan and compiles it into the exact project
schema consumed by `untraced_2d_engine.render_project`. It maps described
actions/emotions to timed head, torso, arm/hand, hair, eye-state and mouth-state
tracks, with scene-specific rain/screen-glow atmosphere. Character definitions
are copied into an identity-locked registry and remain separate per character.

`Local2DVideoProvider.generate_from_scene_plan()` connects that compiler to
the owned offline renderer and FFmpeg encoder. No network model, API key,
subscription, GPU session or generation credit is used by this route.

Important asset constraint: this director requires transparent, separated
character rig layers and a separate scene background. A single flattened PNG
does not contain hidden anatomy; the compiler intentionally rejects it rather
than faking limb animation. The existing Telegram FLUX image stage and the
existing render queue are not switched over yet. That production integration
must wait until the project stores/loads these rig assets and a real sample MP4
passes visual review. Do not describe this milestone as completed reference-
quality generative anime video.


## Reference-video analysis findings (48-second vertical anime short)

The analysed reference contains eight shots (not seven): two character phone reactions,
a phone pickup insert, an emotional close-up, two additional bedroom reactions, a
stacked split-screen, and a rainy-window profile. Its voice is narration/voiceover,
not character dialogue; therefore the observed mouth poses are emotional acting and
must not be described as phoneme lip-sync.

Observable quality targets:
- Keep the two leads' face silhouette, eye design, hair silhouette, outfit, accessories
  and palette stable across shots; use canonical turnarounds and approved transparent
  rig layers rather than re-prompting identity from scratch.
- Separate genuine acting (blink, gaze, brow, mouth, hand/phone action, body shift,
  rain and curtain movement) from camera push-in. Camera zoom alone is not animation.
- Build scenes from foreground, middle-ground and distant background, with different
  focus, lighting and subtle parallax. Use cool moonlight, warm practical light and
  motivated phone-screen glow as separate sources.
- Use restrained shot language: medium shots, insert/prop close-ups, emotional close-ups,
  split-screen and profile framing. Match shot duration and transitions to narration beats.
- The clip does not establish the exact model, FPS, resolution, rig method or generation
  architecture. Those remain unknown until the source file metadata or production pipeline
  is inspected.

Implemented after this analysis:
- The local scene director now schedules multiple deterministic blinks over longer shots
  instead of a single blink at a fixed percentage.
- It creates multi-phase, eased head/torso tracks, a four-phase leg/arm gait for walking,
  and separate hand/phone reach/tap tracks where the scene text supports those actions.
- Hair/fringe/hood details receive restrained secondary motion.
- Mouth open/closed poses remain emotional expression states. Voiceover is explicitly
  not treated as spoken dialogue lip-sync.

Still required before reference-quality production:
- A camera transform stage that applies authored zoom/pan curves to the complete composite;
  current parallax drift is not a full cinematic camera system.
- Proper articulated joint hierarchy, hand/finger poses, occlusion/Z-order management,
  cloth/hair deformation and independently layered foreground/midground/background art.
- An automatic art/asset authoring route that produces clean, animation-ready transparent
  character parts and reconstructs occluded anatomy. The current rig compiler requires
  those assets to be supplied.
- Per-shot render and visual QA against an actual MP4. Unit tests cannot prove anime
  artwork quality, natural acting or temporal stability.


## Gemini visual review remediation — 2026-12-04

The independent 5.5-second bedroom preview scored 4.5/10 and returned NEEDS WORK.
The remediation branch tracks the review defects separately from verified acceptance:

Implemented in the current review branch:
- Removed paired temple ellipses from both the procedural anatomy rig and the actual
  bedroom demo artwork; small ear folds now sit inside the face silhouette.
- Replaced the bedroom demo's angular polygon hair spikes with rounded overlapping hair
  masses and softer strand highlights.
- Disabled independent hair-layer rotation in the anatomy rig until a deformation rig can
  keep the hairline stable; hair remains parented to the head.
- Added regression assertions for transparent outer temple pixels and fixed hair anchoring.
- Increased authored horizontal camera travel and the depth spread of the moon-city and
  curtain planes in the bedroom scene so differential parallax is measurable.
- Added subtle torso breathing scale, opposing shoulder/arm rotations and a small
  synchronized bed-foreground movement.
- Increased the bedroom's cool/warm directional rim-light strength, edge width and softness.
- Added an alpha-masked, position-based radial light-falloff pass for character pixels so
  moon and bedside-lamp sources can tint the character independently of the background.

Not yet verified / still open:
- Full temporal stability across the rendered face, eyes, brows and all frame transitions.
- Organic anime hair strands and variable-width line work.
- True deforming jacket lapels and blanket folds (the current bed foreground only shifts
  as one plate; it is not cloth simulation).
- Visual calibration and acceptance of the new character-surface moon/lamp falloff. The
  current pass is a soft alpha-masked color overlay, not a physically based material shader
  or cast-shadow system.
- A visually inspected bedroom MP4/contact sheet proving parallax and lighting are visible.
- Independent Gemini review at or above 7/10, plus separate audio/video synchronization checks.

Do not mark these items accepted based on unit tests or authored parameter values alone.
The new MP4 and representative frames must be inspected before changing any visual status
to PASS. This branch is not merged or deployed.


## Timed phoneme-to-viseme rig support

The owned 2D renderer now accepts pre-aligned phoneme intervals in the audio_lipsync.phoneme_events field and converts them into mouth-rig states. Each event has start and end (seconds on the full episode timeline) and an ARPAbet phoneme label. The default mapping covers common English ARPAbet phonemes; phoneme_map can override labels for a project's mouth artwork. The default silence state is sil and can be overridden with silence_state.

Example project fragment:

```json
{
  "audio_lipsync": {
    "part_id": "mouth",
    "character_id": "pratu",
    "phoneme_events": [
      {"start": 0.10, "end": 0.22, "phoneme": "M"},
      {"start": 0.22, "end": 0.36, "phoneme": "AE"},
      {"start": 0.50, "end": 0.65, "phoneme": "F"}
    ]
  }
}
```

The selected character's mouth rig part must define artwork states matching the viseme names (sil, PP, E, FF, etc.), or supply a custom phoneme_map and silence_state matching the rig. Events must be finite, within the full episode duration, sorted internally and non-overlapping.

Important boundary: this is a timed phoneme-to-viseme compiler and renderer integration, not a forced aligner. It does not infer phoneme timestamps from raw audio or generate them from Mithi TTS yet. A local forced-alignment backend must produce the timed phoneme events first. Audio-envelope open/closed lip-sync remains available as the fallback when only an audio file is supplied. Accurate Marathi/Hindi phoneme alignment and per-language viseme calibration remain unverified.


## Zero-paid image-to-video architecture

- Google Flow is image-generation only. The Flow connector has no video command or video-credit option.
- For motion generation, an optional ComfyUI adapter supports a user-operated ComfyUI instance with an already-installed open-source image-to-video workflow/model. It uses the ComfyUI API workflow JSON and the placeholders `__UNTRACED_IMAGE__`, `__UNTRACED_PROMPT__`, and `__UNTRACED_OUTPUT_PREFIX__`.
- This adapter is self-hosted, not a free hosted inference service. It requires compatible GPU hardware, ComfyUI, model weights and a configured API workflow. No automatic download, billing, credits, hosted paid API or paid fallback is permitted.
- The adapter is infrastructure only: a real representative clip still needs to be generated and reviewed for natural body movement, facial acting, identity consistency, temporal stability and camera direction. Do not claim cinematic quality until that QC passes.
- The existing rig-based local renderer remains the preferred deterministic path when transparent character parts and a complete animation manifest are available.


## Six-preset mood-aware anime style director

`services/anime_style_director.py` provides six reusable visual presets: Modern
Cinematic, 90s Retro, Painterly/Nature, Manga Sketch, Bold Action and Lo-Fi.
It can infer a preset from scene mood/action or honor an explicit project choice.
The script compiler locks one selected style across all shots in an episode and
uses the character bible to carry approved face, hair, body and costume details
into each image prompt. Each scene receives a separate image prompt and motion
prompt. This is prompt compilation, not a claim that a prompt alone generates
motion; motion must be executed by the configured free/local animation backend.

## Canonical character reuse across scenes

A recurring character is authored once per project as a canonical identity and one
QC-approved 16-part rig pack. The approved reference image, rig manifest and every
transparent part are checkpointed under the same stable character ID in private
Drive. The manifest's `reference_sha256` must match the separately checkpointed
canonical reference file; the render runner rejects a mismatched reference/rig pair.

Every scene references that same character ID. The scene compiler creates a new
sprite instance and scene-specific motion/pose/expression tracks, but it reuses the
same character registry entry and the same rig asset paths. It must not generate or
substitute a new character image per scene. Scene backgrounds are separate assets
and may change from scene to scene; character identity assets do not.

Allowed scene-to-scene changes: pose, position, scale, facing direction, expression,
eye/mouth state, action, lighting and camera. Locked identity anchors remain fixed:
face geometry, eye spacing, hair silhouette, skin tone, body proportions, costume,
accessories, line-art style and palette. Any changed canonical reference requires
a newly generated rig pack and independent visual QC; it cannot silently overwrite
or mix with the previous rig.

A missing rig part, hash mismatch, unapproved QC state or unknown character ID is a
hard render blocker. The engine must not fall back to a flattened scene image,
create a one-off character per shot, or silently use a different character's art.
