# Full-body CHAR_PRATIK actor replacement

## Status and non-goals

This is an implementation contract, not a claim that full-body replacement is already available. The current Reel renderer only reframes the source video and retains its audio. It must not be described as an actor replacement.

The feature is CPU-first, cloud-runner compatible, free/open-source by default, and must not depend on Colab, a local GPU, paid inference APIs, or automatic paid fallbacks.

## Required processing stages

1. **Input probe** — record source duration, frame rate, dimensions, rotation metadata, and audio stream. Reject corrupt or unsupported inputs without changing the source.
2. **Person detection and identity tracking** — identify the target person consistently across frames; handle missed detections and multiple people. Never silently switch the target.
3. **Temporal body segmentation** — produce a per-frame person mask, stabilize it over time, and preserve hair/clothing edges as well as possible.
4. **Background reconstruction** — remove the source actor from the original scene. Prefer temporal inpainting using neighboring frames; a single-frame fill is insufficient for moving cameras or revealed backgrounds.
5. **Pose extraction** — estimate body landmarks per frame, smooth jitter, retain confidence values, and detect occlusion/low-confidence intervals.
6. **Rig motion retargeting** — map tracked landmarks to the CHAR_PRATIK 2D rig, preserving limb lengths and joint limits. The rig must be a complete, visually QC-approved pack of 16 independent transparent RGBA parts plus a manifest.
7. **Compositing** — render the rig over the reconstructed background at source timing and frame count. Preserve source audio unchanged unless the user explicitly requests otherwise.
8. **QC and approval** — verify output duration/audio, frame coverage, mask/pose confidence, identity consistency, no visible source actor, no severe edge flicker, and no missing rig parts. Send a Telegram preview only after QC. Publishing remains a separate explicit approval action.

## Required CHAR_PRATIK assets

`head`, `torso`, `left_upper_arm`, `left_lower_arm`, `left_hand`, `right_upper_arm`, `right_lower_arm`, `right_hand`, `left_upper_leg`, `left_lower_leg`, `left_foot`, `right_upper_leg`, `right_lower_leg`, `right_foot`, `eyes`, `mouth`

Each part must be an independently authored transparent PNG with visible and transparent pixels. The master reference is identity guidance only; a flattened reference sheet cannot reveal occluded anatomy or automatically become clean separated layers. Do not mark the pack complete until all 16 parts pass machine validation and visual identity review.

## CPU-first implementation constraints

- Keep FFmpeg for probing, decoding, encoding, and audio muxing.
- Evaluate open-source CPU-capable pose and segmentation models only after verifying their licenses, runtime dependencies, model download source, and memory/latency on the actual cloud runner.
- Cache pinned model files in the approved private asset store; never download arbitrary model files at runtime.
- Use bounded frame batches and temporary files so a 3-minute Reel cannot exhaust runner memory or disk.
- If segmentation, tracking, inpainting, or pose confidence fails, stop and report the failed stage. Never fall back to the current blur-fill reframing and label it as a replacement.

## Acceptance tests before enabling the Telegram route

- Synthetic short clip with a moving person: stable track ID and pose landmarks on every expected frame.
- Mask temporal stability test with measurable flicker threshold.
- Background reconstruction test with the source person absent from output.
- Rig completeness test: exactly 16 required part IDs, transparent RGBA PNGs, manifest and visual review.
- Retargeting test: no limb-length drift beyond configured tolerance and no detached joints.
- Audio preservation test: output audio stream present and duration aligned to source within one frame.
- Full render test: output frame count and duration match source; 9:16 framing; no source actor visible; no blank or frozen intervals.
- End-to-end Telegram test: source video -> processing -> QC -> private Drive checkpoint -> preview -> approval. Verify that approval does not publish until the separate publishing step is explicitly invoked.

## Rollout gate

Do not route production Reel requests to this feature until every acceptance test passes on the deployed CPU runner. Until then, the existing reframing path must be clearly identified as reframing-only and must not be presented as CHAR_PRATIK replacement.
