# UNTRACED Character Asset Pipeline V1

This stage turns an approved Character Bible entry into a repeatable, reference-locked
asset brief and provides strict intake QC for the resulting transparent PNG parts.

## What it does

- Compiles one prompt for each of the 16 required rig components.
- Carries the character's identity anchors, face, hair, skin, outfit, palette and
  negative constraints into every component prompt.
- Requires an approved full-character reference image as the source of truth.
- Records a zero-paid policy: image-only generation, no video generation, no paid
  services and no automatic paid fallback.
- Validates the completed pack: all 16 parts must exist as decodable PNGs, contain
  visible pixels and contain transparent pixels. The reference image must also decode.
- Rejects missing parts, duplicate IDs, path traversal, opaque backgrounds and empty files.
- The Flow rig connector first removes the flat neutral background with the strict edge-connected cutout. If the generated background is uneven, it can fall back to local CPU U²-Net (`u2net`) via `rembg`; no image is uploaded to a background-removal API and no credits are used.

## What it does not claim

The module compiles prompts and validates image files; it does not itself generate
image pixels. It does not cut a flattened illustration into anatomically correct
layers, recover hidden pixels, or guarantee face identity from a prompt. Every part
must be authored/generated from the approved reference using an image-only provider
or a user-operated local workflow. A human visual identity review remains mandatory.

For the optional local U²-Net fallback, install `pip install -r requirements-flow-rig.txt`. The model weights are downloaded once to the local machine on first use. U²-Net removes the background from each separately generated component; it does not split a flattened full-body image or reconstruct hidden anatomy.

Google Flow, when used, is permitted for image generation only. No Flow video credits,
Veo, hosted video inference, paid API, billing activation or paid fallback is permitted.
A local provider may be used only when the user already has the required local hardware,
model and workflow; this repository does not provision paid or hosted compute.

## Python API

```python
from untraced_2d_engine.character_design_lock import get_character_design
from untraced_2d_engine.character_asset_pipeline import build_character_asset_brief

profile = get_character_design("pratu")
profile["character_id"] = "pratu"
brief = build_character_asset_brief(
    profile,
    reference_image="references/pratu-approved.png",
    output_path="character_assets/pratu/asset_brief.json",
)
print(len(brief["assets"]))  # 16 component prompts
```

The output JSON is a production brief, not a completed asset pack. After the 16
transparent PNG components have been authored and placed beside the manifest (or
under the configured asset root), create/update the manifest's `assets` entries
with their actual filenames and run:

```bash
python -m untraced_2d_engine.character_asset_pipeline \
  character_assets/pratu/character_asset_manifest.json \
  --asset-root character_assets/pratu
```

A successful result means the files pass structural PNG/transparency checks. It does
not mean the face, costume or anatomy has passed visual review, nor that the rig is
ready for animation. The next stage remains rig authoring and the strict rig-manifest
validator in `untraced_2d_engine/rig_authoring.py`.
