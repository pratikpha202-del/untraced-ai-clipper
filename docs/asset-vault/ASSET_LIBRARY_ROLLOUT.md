# UNTRACED Permanent Asset Library — Rollout Plan

## Purpose

Build one reusable, cross-project asset library for UNTRACED stories, series and videos. This is a permanent studio capability, not a story-specific asset folder.

Constraints: free-only, commercial-use clearance required, no paid providers, no GPU/Colab dependency, no R2, and no Rigby2D. Licensed binary assets must never be committed to Git or placed in a public bucket.

## Storage destination

The existing Google Drive integration creates this private hierarchy:

```text
UNTRACED_PRIVATE_STORAGE/
  UNTRACED_ASSET_VAULT/
    quarantine/
      <pack-id>/
        <original pack files and folders>
        untraced_bundle_manifest.json
        LICENSE_EVIDENCE.txt
    bundles/
      <approved-pack-id>/
        <immutable approved asset pack>
        untraced_asset_manifest.json
        LICENSE.txt
```

- `quarantine/` is the only destination used by the current import flow.
- `bundles/` is the target for packs only after provenance, license, visual style, technical format and runtime checks pass.
- Never promote a pack just because a website labels it “free” or because a license string was detected.
- Keep project-specific generated character art in each project's own private Drive folder; only reusable neutral assets and approved character templates belong in the shared vault.

## What belongs in the shared library

| Collection | Reusable contents | Production rule |
|---|---|---|
| Character templates | Blank model-sheet layouts, expression/pose templates, separated-part naming conventions, mouth/blink state templates | Generate each story's actual character identity from its approved script; do not force generic game sprites into anime roles |
| Backgrounds | Layered interiors/exteriors, environment plates, parallax layers, weather/day-night variants | Must be separable and suitable for cinematic camera movement |
| Props | Handheld objects, furniture, vehicles, historical/modern set dressing | Reuse only when scene period and geography match |
| Effects | Rain, fog, smoke, fire, dust, light leaks, particles | Preserve alpha and document blend/timing expectations |
| Motion references | Walk/run/idle/gesture timing references and frame metadata | Reference only until a compatible owned renderer is verified |
| Audio | Ambience, foley, transitions, music beds and loop metadata | Separate ingestion path is required; current image-pack importer is not an audio importer |
| Fonts | Subtitle/title fonts and license evidence | Embed only after font license and renderer support are verified |
| Technical templates | Manifests, rig schemas, QC checklists, prompt templates and voice-profile structure | Store versioned text/JSON templates in Git; no secrets or user tokens |

## Source shortlist and acquisition policy

1. **Kenney** — https://kenney.nl/assets  
   First-choice source for neutral props, effects, UI and simple environment components. Verify the exact pack's CC0 terms and public download before import. Its visual style is generally game-art, so do not treat it as the premium anime character art source.

2. **Tiddybub curated 2D assets** — https://github.com/Tiddybub/2d-assets  
   Discovery catalogue only. The repository claims CC0 and provides per-pack `SOURCE.md`; audit the exact source file for every selected pack. Do not bulk-import the catalogue or infer the license of one pack from another.

3. **OpenGameArt** — https://opengameart.org/  
   Per-item license review only. Accept only exact licenses on the engine's commercial-use allow-list and retain creator/attribution details.

4. **itch.io game assets** — https://itch.io/game-assets  
   Per-pack review only. “Free” and search tags are not license grants. The exact pack page must state the license and provide an allowed public archive.

5. **SpriteCanvas** — https://spritecanvas.com/free-sprite-sheets/  
   Candidate source for sprite-sheet/effect packs. Verify the exact pack page and source evidence before importing.

Exclude personal-use-only, non-commercial, no-derivatives, unknown, unclear or AI-processing-restricted packs from production. Keep uncertain packs out of the approved library.

## Current implementation audit (2026-12-11)

Already present in the repository:

- `docs/asset-vault/COMPLETE_ASSET_VAULT.md`: shared-vault contract and folder convention.
- `untraced_2d_engine/asset_sources.json`: source catalogue and license policy notes.
- `untraced_2d_engine/asset_vault.py`: manifest, path, hash, license and rig validation.
- `untraced_2d_engine/asset_bundle_importer.py`: public-page ZIP importer with archive safety limits and license detection.
- `services/google_drive.py`: per-user Drive folder creation and upload functions.
- `services/drive_asset_library.py`: uploads imported packs to the user's private Drive quarantine.
- `main.py`: Settings → Asset Library import UI.
- Unit tests exist for the vault contract and private Drive upload flow.

Important gaps before the vault is considered production-ready:

1. The importer currently writes `untraced_bundle_manifest.json`, while the validator expects `untraced_asset_manifest.json` with additional required fields. A canonical conversion/validation step is required.
2. The current Drive import path uploads to quarantine; a safe review/promote operation into `bundles/` still needs to be implemented.
3. The current importer is image/archive-oriented. Audio and font acquisition need separate, license-aware ingestion paths.
4. The existing importer test uses a mocked import; it does not prove that a real public pack can be downloaded, uploaded to the user's Drive, and validated end-to-end.
5. Runtime declarations must remain `metadata_only` unless the corresponding animation/audio renderer adapter has passed fixture-based tests. Storing a Spine/Live2D/Lottie bundle does not make that runtime executable.

## Rollout order

### Phase 1 — Make imports trustworthy
- Normalize importer output to the canonical vault manifest.
- Preserve a source/license evidence snapshot and attribution text.
- Validate file hashes, archive safety, allowed extensions, and manifest before upload.
- Add tests for malformed archives, license rejection, missing evidence, manifest normalization and Drive retry/idempotency.

### Phase 2 — Add starter packs
- Import a small number of useful packs (start with props, effects and layered backgrounds).
- Review the actual visual style and technical quality manually.
- Keep unsuitable game-style art in quarantine; do not use it as final anime character art.
- Promote only approved packs and keep their pack IDs immutable.

### Phase 3 — Connect production
- Add a read-only shared-vault search for scene planning.
- Require an explicit asset match; fail closed on ambiguous matches.
- Copy/reference only the selected assets into the active project's private folder and record pack ID, file hash and attribution in the project manifest.
- Do not allow a shared asset to replace a story's character identity references.

### Phase 4 — Audio and motion
- Add separate audio ingestion and license evidence for SFX/music.
- Add format-specific animation adapters only after a real fixture render passes.
- Keep unsupported formats stored as `metadata_only`; never silently fall back to a slideshow.

## Acceptance gates

- No asset reaches production without an exact approved license and retained evidence.
- Every stored file has a SHA-256 hash and stable pack ID.
- Quarantine is never searched by production.
- Shared assets are read-only during scene planning.
- Character identity remains story-specific and locked across all scenes/parts.
- A failed import or QC check cannot damage an existing approved pack.
- Drive credentials stay inside the authenticated app session; no tokens in GitHub Actions, logs, manifests or public URLs.
- No R2, paid service, GPU or Colab is introduced.
