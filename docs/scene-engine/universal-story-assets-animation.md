# Universal Story Assets and Animation Engine

The existing renderer already supports 9:16/16:9/4:5 output, authored camera keyframes (pan/zoom), layered parallax, animated PNG sequences/sprite sheets, rigged character parts, timed mouth/viseme states, dialogue subtitles, scene transitions and FFmpeg audio mixing. This change adds a reusable story-type asset layout and a provenance-aware loader; it does not replace those animation systems with still-image slides.

## Common project layout

```text
story-project/
  story_manifest.json
  assets/
    backgrounds/
    characters/<character-id>/rig.json
    props/
    sfx/
    music/
    fonts/NotoSansDevanagari-Bold.ttf
    bundles/<imported-pack>/untraced_bundle_manifest.json
  audio/
  subtitles/
  renders/
```

Create it with `initialize_story_project("path/to/story-project")`. Existing files are not overwritten.

## Supported story types

`romantic`, `college`, `horror`, `suspense`, `moral`, `motivational`, `comedy`. Aliases such as `love` and `thriller` are normalized. Presets rank likely background/prop tags; ties require an explicit asset path rather than random selection.

## Asset import and licence safety

`load_imported_bundle_assets(assets_root)` indexes only imported manifests with `license_status=approved`, supported exact licence IDs, safe in-bundle paths, existing files and matching SHA-256 hashes. CC-BY/OGA-BY attribution text is carried into the resolved story plan. Quarantined or modified assets are never selected.

## Story planning

Call `resolve_story_asset_plan(script, assets_root)` with a script object containing `story_type` and `scenes`. Each scene may provide an explicit project-relative `background`; otherwise a unique licensed bundle candidate is selected from story tags. Character folders must contain `rig.json` or the required body/head files. Loose images are never assumed to be aligned rig parts.

## Actual animation, not slideshow

Pass the resolved/author-authored scene graph into the existing `render_project` pipeline. Use character `rig.json`, sprite `animation`/named clips, timed `part_states` or `audio_lipsync` for motion. Camera examples use `camera.keyframes` with `zoom`, `x`, `y`; background layers use `depth` for parallax. The engine's subtitle renderer accepts scene-level `subtitle_style.font_path` for a bundled Devanagari font.

## Voice

The existing `DialogueAudioPipeline` accepts a synthesizer backend and mixes scene-timed speech. The repository includes a local Mithi Edge adapter. Edge TTS is network-served rather than an offline local engine; it is not silently substituted for the local backend. Lip-sync remains driven by timed phoneme/viseme events or the engine's audio timeline, not a random mouth toggle.

## CLI/API status

This is a library API and schema helper. It does not silently download assets from websites or render until the source packs pass the importer's licence gate and the character rig has been authored/QC-approved.
