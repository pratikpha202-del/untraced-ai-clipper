# Free asset and voice plan for UNTRACED 2D production

This guide records the reusable, no-paid-fallback asset strategy for the owned
2D renderer. It is deliberately licence-aware: a download page saying "free"
does not mean every asset is public domain or safe for commercial publishing.

## 1. Character artwork and facial layers

Preferred input is one identity-locked transparent PNG rig per character, with
separate parts and pivots. The renderer already supports parented rig parts,
transparent PNG assets, timed part states, cross-fades, idle motion, performance
poses, inverse kinematics and gait.

For a lightweight talking-head fallback, prepare aligned transparent PNGs at a
common canvas size (1080x1920 for 9:16):

- body.png: complete body and face base, with mouth/eye overlay areas omitted
- eyes_open.png and eyes_closed.png
- mouth_closed.png, mouth_half.png and mouth_open.png

All facial overlays must share exactly the same canvas and registration point.
Do not resize or recenter individual overlays independently. A real 16-part
character rig is preferred for full-body action; six facial/body overlays alone
do not create independent arm/leg articulation.

Possible asset discovery sources:

- itch.io free game assets: inspect the individual pack's licence and permitted
  commercial use; "free" packs may have custom restrictions.
- OpenGameArt: filter for CC0 or CC-BY. Keep author, source URL, licence name and
  attribution text in the project asset manifest. Do not treat all uploads as
  copyright-free.
- ibisPaint X, Krita, OpenToonz and Tahoma2D can be used to author or edit
  transparent layers. App availability and feature limits may vary by platform.

Do not use anime screenshots, traced frames, fan art, or recognisable copyrighted
characters as reusable production assets unless the rights are explicitly held.

## 2. Background plates and cinematic environment layers

The scene background authoring stage is available in
`untraced_2d_engine.scene_background_authoring`. It accepts local segmentation,
inpainting and independent visual-QC callbacks and writes hash-verified,
resumable background plates. It does not bundle model weights or silently use
the original flattened scene image as a background.

Recommended free-runtime model arrangement:

1. Segment every foreground character/person with a local SAM/SAM2-compatible
   model, producing a union mask.
2. Reconstruct the hidden environment with a local LaMa-compatible inpainter.
3. Run independent visual QC for missing limbs, residual silhouettes, warped
   architecture, repeated textures, lighting mismatch and scene identity.
4. Save only a QC-passed plate; preserve the original image and checkpoint.
5. Split suitable plates into distant/mid/near transparent layers for parallax.
   Do not invent depth layers where the image does not contain enough evidence.

Background discovery sources include OpenGameArt, itch.io environment packs,
Pexels and Pixabay. Verify the exact item licence and save its attribution
metadata. For original generated artwork, use a provider only when its free
terms, output rights and availability are acceptable; no paid generation
fallback is allowed.

Suggested UNTRACED art direction for horror scenes: cinematic 2D anime
environment painting, detailed architecture, controlled dark teal/blue shadows,
warm practical lights, atmospheric fog, rain only when the scene calls for it,
clear foreground/midground/background separation, and clean negative space for
character placement and subtitles. Keep each scene's visual prompt and lighting
consistent with its approved story beat.

## 3. Lip-sync layer contract

The owned renderer now supports a language-independent three-state RMS baseline.
For each character, register a mouth rig part with state names mapped to the
aligned PNG files:

```json
{
  "id": "mouth",
  "asset": "characters/hero/mouth_closed.png",
  "states": {
    "closed": "characters/hero/mouth_closed.png",
    "half": "characters/hero/mouth_half.png",
    "open": "characters/hero/mouth_open.png"
  },
  "parent": "head",
  "pivot": [0, 0],
  "transition_seconds": 0.08
}
```

Project audio settings can select the envelope thresholds:

```json
{
  "audio_lipsync": {
    "asset": "audio/narration.wav",
    "character_id": "hero",
    "part_id": "mouth",
    "threshold": 0.018,
    "open_threshold": 0.08,
    "medium_state": "half"
  }
}
```

Silence maps to closed, moderate energy to half-open, and high energy to open.
The timeline is smoothed to suppress isolated one-frame pops. Thresholds should
be calibrated against the actual narration recording and voice; loudness is not
the same as phoneme identity. This RMS path is a baseline, not phoneme-accurate
lip-sync. Timed phoneme/viseme events can be supplied separately through the
existing phoneme timeline interface when a compatible aligner is available.
The current ARPAbet map is not a ready-made Marathi/Hindi forced aligner.

Eyes can use the same timed part-state mechanism (open/closed), with character
specific blink keyframes. Avoid a fixed synchronized blink on every character.

## 4. Subtitles, music and voices

- Marathi/Hindi subtitle rendering uses Pillow with a shaping-capable Devanagari
  font where installed. Noto Sans Devanagari is a practical default; Google Fonts
  fonts are generally under the SIL Open Font License, but retain the font's
  licence file with the asset.
- Existing subtitle rendering supports a speaker label and dialogue panel.
  Word-by-word karaoke highlighting/glow still needs a word-timing source; do
  not fake word timing from the full sentence duration.
- Existing audio encoding supports narration, looped music and ambience, with
  sidechain compression to lower music under speech. It also has offline
  procedural score moods (dark mystery, romantic emotional, high-energy sci-fi)
  that need no music download or network call.
- Pixabay Music and YouTube Audio Library are discovery options, not a blanket
  copyright guarantee. Check the exact track terms, Content ID restrictions and
  attribution requirements; save a copy of the licence/track metadata.
- Edge TTS can be offered as an optional online voice provider only. It is not
  bundled, not guaranteed unlimited, may change availability/terms, and needs
  network access. Keep the existing narration/provider abstraction and prefer
  already-approved narration checkpoints for resume.

## 5. Free hosting and realistic limits

The owned renderer uses Python/Pillow and a system FFmpeg binary. The render
runner must install FFmpeg and its Python dependencies in its actual runtime.
The GitHub Actions runner is ephemeral and has job/time/resource limits.
Hugging Face Spaces free hardware can sleep and has changing quotas; do not
promise 24x7 uptime, 16 GB RAM, or reliable long-video rendering. A cron ping
does not remove provider limits or guarantee availability.

A free Colab session may be used as an optional local model runner for SAM/SAM2
and LaMa, but GPU allocation, session duration and network transfer are not
guaranteed. The production workflow must checkpoint per scene and resume rather
than assume one uninterrupted session.

## 6. Current implementation map and remaining integration gates

Already present in the owned engine:

- layered PNG character rigs, pivots, parent transforms and identity registry
- camera pan/zoom, background parallax and scene atmosphere
- timed eye/mouth part states, phoneme-event mapping and audio-envelope lip-sync
- performance poses, spring lag, IK and gait for authored rigs
- Devanagari subtitle panel and speaker label
- BGM/ambience mixing with voice sidechain ducking
- offline procedural BGM generation

Added in this change:

- three-state closed/half/open RMS mouth timeline with configurable thresholds
- renderer configuration for those thresholds and regression tests

Still required before the active horror project can pass the owned 2D render gate:

- actual separated, QC-passed character rig assets and correct pivots
- independently reconstructed background plates (the authoring module needs
  provisioned local segmentation/inpainting/QC callbacks)
- project-specific animation-scene authoring manifest linking each scene to
  its plate, character rig, positions, dialogue and timing
- end-to-end render-runner/Telegram integration test using the current project's
  private Drive checkpoints

Never claim the current story is rendered until a valid 9:16 MP4 passes final
video QC and its preview is delivered through the existing approval workflow.

## Production integration hardening (2026-12)

The owned Story renderer now carries each validated dialogue line's `speaker_id` through the animation plan and scene compositor. Dialogue speakers are guaranteed to be included in the scene cast; group shots receive distinct ground-plane positions and the active speaker is emphasized. Scene dialogue and speaker labels are passed into the existing subtitle renderer so subtitles are enabled by default.

Character dialogue TTS is scheduled using measured WAV durations. If a generated line would overlap the preceding character line, it is shifted to start after the previous line plus a short pause. The dialogue track ducks the narration bus through FFmpeg sidechain compression, and the final scene is extended to the real mixed-audio duration. Per-speaker mouth-state events are applied to the matching character rig and split correctly across scene boundaries.

Character Bible location IDs and fixed visual details are preserved in the scene plan. The private-asset authoring path and CPU-only procedural renderer reuse one environment plate for all shots in the same locked location; camera movement and scene action can vary without randomly redesigning the set.

Final MP4 QC checks for solid black edge bars and uses a tighter audio/video duration tolerance to catch clipped speech. These checks are deterministic CPU-only checks; they do not claim to replace semantic visual review of character identity or acting.
