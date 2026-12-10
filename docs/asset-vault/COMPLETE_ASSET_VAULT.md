# UNTRACED Complete Asset Vault

The private Asset Vault is a reusable, cross-project library contract for cinematic 2D production. Store source files in the user's private Google Drive; never commit licensed binaries to Git or copy assets to a public bucket.

## Asset families

- **Characters:** canonical reference art, modular separated PNG parts, layered PSD/PNG sources, rig manifests, expressions, mouth shapes and blink states.
- **Rig formats:** `modular_png_json` is the native Python-first format; DragonBones and Spine bundles retain their skeleton/atlas/texture files; Live2D retains model/settings/texture/motion files; Lottie retains its JSON and referenced image assets.
- **Backgrounds:** layered far/mid/front plates for parallax, plus day/night/weather variants.
- **Props and effects:** reusable foreground objects, overlays, particles and lighting elements.
- **Audio:** music beds and SFX, with original file, codec, duration, loop/trim metadata and intended timeline tags.
- **Fonts:** TTF/OTF/WOFF2 files with original OFL or other approved license evidence.

A format being storable does not mean its animation runtime is available. Each rig declares a `runtime_mode`; the render system must have that adapter installed and tested before marking a clip render-ready. Live2D, Spine and DragonBones files must not be flattened or described as natively animated by Python just because their metadata is JSON. Unsupported formats remain preserved as source assets with `metadata_only` until an adapter is verified.

## Folder layout

```text
UNTRACED_ASSET_VAULT/
  bundles/<pack-id>/
    untraced_asset_manifest.json
    LICENSE.txt
    source/
    characters/<character-id>/
    backgrounds/<location-id>/
    props/
    effects/
    audio/music/
    audio/sfx/
    fonts/
  quarantine/
```

Quarantine is never searched by production. Bundles are immutable after approval; a changed file creates a new version/pack ID.

## Manifest contract (schema version 1)

Every pack must record creator, source URL, exact SPDX-like license identifier, license URL, original license evidence file, attribution, tags, and SHA-256 for every file. Each file declares its category, format and runtime mode.

Example modular rig fragment:

```json
{
  "schema_version": 1,
  "pack_id": "anime-character-01",
  "creator": "Creator name",
  "source_url": "https://creator.example/pack",
  "license_id": "CC0-1.0",
  "license_url": "https://creator.example/license",
  "license_status": "approved",
  "license_evidence_path": "LICENSE.txt",
  "attribution_required": false,
  "files": [
    {
      "path": "characters/hero/head.png",
      "sha256": "<64-character-sha256>",
      "category": "character_rig",
      "format": "modular_png_json",
      "runtime_mode": "native_python",
      "tags": ["anime", "hero"]
    },
    {
      "path": "characters/hero/torso.png",
      "sha256": "<64-character-sha256>",
      "category": "character_rig",
      "format": "modular_png_json",
      "runtime_mode": "native_python",
      "tags": ["anime", "hero"]
    }
  ],
  "character_rig": {
    "format": "modular_png_json",
    "runtime_mode": "native_python",
    "parts": [
      {"name": "head", "path": "characters/hero/head.png", "pivot": {"x": 0.5, "y": 0.2}, "z_index": 4},
      {"name": "torso", "path": "characters/hero/torso.png", "pivot": {"x": 0.5, "y": 0.5}, "z_index": 2}
    ],
    "joints": [],
    "animations": {"idle": []},
    "mouth_shapes": ["closed", "open", "wide"],
    "blink": {"open": "eyes_open.png", "closed": "eyes_closed.png"}
  }
}
```

The example is a contract illustration, not an imported asset. Replace placeholders with real file hashes and keep the actual license text/source snapshot.

## Commercial-use gate

The validator currently allows only these exact identifiers: CC0-1.0, CC-BY-3.0, CC-BY-4.0, OGA-BY-3.0, OGA-BY-4.0, OFL-1.1, MIT, Apache-2.0, BSD-2-Clause and BSD-3-Clause. This is an allow-list, not a claim that all files found online are cleared. The exact asset's license and source evidence must still be retained. Personal-use-only, unknown, missing or ambiguous licenses are rejected/quarantined. Do not assume a marketplace's "free" label grants commercial video rights.

## Validation guarantees

`untraced_2d_engine.asset_vault.validate_asset_pack` checks manifest schema, creator/source/license evidence, approved license ID, safe in-pack paths, file existence, SHA-256 integrity, asset category/format/runtime declarations, and modular rig part references/pivots/draw order. `find_assets` selects the unique highest tag match and fails closed on ties. It never downloads assets or imports a quarantined pack.

## Production behavior and remaining adapters

- Keep the private shared vault read-only during scene planning; imports are a separate explicit operation.
- Reuse a background plate, prop or character part only as that asset, never as a precomposed full-scene image behind a second animated character.
- Modular PNG rigs can be driven by the owned Python engine once its renderer consumes the validated pivot/joint/animation manifest.
- DragonBones, Spine, Live2D and Lottie require explicit compatible runtime adapters and fixture-based render tests.
- Audio assets require a timeline mixer that handles duration, gain, fades, ducking, loop points and scene synchronization.
- Background parallax requires layer grouping and per-layer camera offsets.
- Fonts require registration/embedding and attribution checks in title/subtitle rendering.
- No paid fallback, public storage, R2 billing, or slideshow fallback is introduced.

This PR adds the validated multi-format manifest/catalog contract and regression tests. It does not claim that Google Drive mounting, external pack downloads, third-party runtimes, audio mixing or all render-worker call sites have been deployed; those remain separate integration gates.
