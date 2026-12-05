"""Zero-paid character asset brief and intake QC for the UNTRACED 2D engine.

This module prepares reference-locked prompts and validates independently authored
transparent PNG parts. It does not pretend to generate pixels, segment flattened
images, or recover occluded anatomy. Image creation remains an explicit upstream
step using an approved image-only provider or a user-supplied local workflow.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from PIL import Image


REQUIRED_CHARACTER_ASSET_PARTS = (
    "head", "torso",
    "left_upper_arm", "left_lower_arm", "left_hand",
    "right_upper_arm", "right_lower_arm", "right_hand",
    "left_upper_leg", "left_lower_leg", "left_foot",
    "right_upper_leg", "right_lower_leg", "right_foot",
    "eyes", "mouth",
)

_PART_GUIDANCE = {
    "head": "full head silhouette including ears, hair and neck connection; keep face unobstructed",
    "torso": "torso and costume only, with shoulder and hip overlap margins for joints",
    "left_upper_arm": "left upper arm from shoulder to elbow, neutral anatomical pose, overlap padding at both joints",
    "left_lower_arm": "left forearm from elbow to wrist, overlap padding at both joints",
    "left_hand": "left hand with five anatomically plausible fingers, neutral relaxed pose",
    "right_upper_arm": "right upper arm from shoulder to elbow, neutral anatomical pose, overlap padding at both joints",
    "right_lower_arm": "right forearm from elbow to wrist, overlap padding at both joints",
    "right_hand": "right hand with five anatomically plausible fingers, neutral relaxed pose",
    "left_upper_leg": "left thigh from hip to knee, costume continuity and overlap padding at both joints",
    "left_lower_leg": "left lower leg from knee to ankle, costume continuity and overlap padding at both joints",
    "left_foot": "left foot and shoe, anatomically plausible neutral side-facing pose",
    "right_upper_leg": "right thigh from hip to knee, costume continuity and overlap padding at both joints",
    "right_lower_leg": "right lower leg from knee to ankle, costume continuity and overlap padding at both joints",
    "right_foot": "right foot and shoe, anatomically plausible neutral side-facing pose",
    "eyes": "eye layer only, aligned to the approved face reference; include open and closed expression states",
    "mouth": "mouth layer only, aligned to the approved face reference; include neutral, open and closed states",
}


class CharacterAssetPipelineError(ValueError):
    """Invalid character identity brief or generated asset pack."""


def _profile_text(profile: dict[str, Any], key: str) -> str:
    value = profile.get(key, "")
    if isinstance(value, dict):
        return "; ".join(f"{k}: {v}" for k, v in value.items())
    if isinstance(value, (list, tuple)):
        return "; ".join(str(item) for item in value)
    return str(value).strip()


def build_character_asset_brief(
    profile: dict[str, Any],
    *,
    reference_image: str,
    output_path: str | Path | None = None,
) -> dict[str, Any]:
    """Build a reference-locked per-part image prompt pack from a Character Bible entry."""
    if not isinstance(profile, dict):
        raise CharacterAssetPipelineError("character profile must be an object")
    character_id = str(profile.get("character_id") or profile.get("id") or "").strip()
    if not character_id:
        raise CharacterAssetPipelineError("character_id (or id) is required")
    if profile.get("identity_lock") is not True:
        raise CharacterAssetPipelineError("identity_lock=true is required before asset authoring")
    reference = str(reference_image or "").strip()
    if not reference:
        raise CharacterAssetPipelineError("an approved full-character reference_image is required")

    anchors = _profile_text(profile, "identity_anchors")
    description = _profile_text(profile, "description")
    face = _profile_text(profile, "face")
    hair = _profile_text(profile, "hair")
    skin = _profile_text(profile, "skin_description")
    outfit = _profile_text(profile, "outfit")
    palette = _profile_text(profile, "palette")
    negatives = _profile_text(profile, "negative_constraints")
    identity = " | ".join(x for x in (
        f"Character description: {description}" if description else "",
        f"Face: {face}" if face else "",
        f"Hair: {hair}" if hair else "",
        f"Skin: {skin}" if skin else "",
        f"Fixed outfit: {outfit}" if outfit else "",
        f"Palette: {palette}" if palette else "",
        f"Identity anchors: {anchors}" if anchors else "",
    ) if x)
    if not identity:
        raise CharacterAssetPipelineError("profile must contain a usable visual identity description")

    assets = []
    for part_id in REQUIRED_CHARACTER_ASSET_PARTS:
        guidance = _PART_GUIDANCE[part_id]
        prompt = (
            "Create one isolated production-ready 2D anime character component on a "
            "fully transparent RGBA background. Use the supplied approved full-character "
            f"reference image ({reference}) as the visual source of truth. "
            f"Character ID: {character_id}. {identity}. "
            f"Component to draw: {part_id} — {guidance}. "
            "Match the reference exactly: do not redesign the face, hair, skin tone, "
            "body proportions, costume, fabric, accessories or line-art style. "
            "Keep the complete visible component inside the canvas with clean antialiased "
            "edges, no background, no floor, no cast shadow, no text, no watermark. "
            "Preserve extra overlap pixels at joints where applicable so adjacent parts "
            "do not expose gaps during rotation. Do not invent hidden anatomy; if the "
            "reference does not establish a required detail, flag it for human review."
        )
        if negatives:
            prompt += f" Forbidden changes: {negatives}."
        assets.append({
            "id": part_id,
            "filename": f"{part_id}.png",
            "prompt": prompt,
            "required": True,
            "transparent_rgba": True,
        })

    brief = {
        "schema_version": 1,
        "character_id": character_id,
        "identity_lock": True,
        "reference_image": reference,
        "generation_policy": {
            "provider_mode": "image_only",
            "paid_services_allowed": False,
            "automatic_paid_fallback": False,
            "generate_video": False,
            "reference_is_authoritative": True,
            "flattened_image_segmentation_claimed": False,
        },
        "identity_signature": {
            "description": description,
            "face": face,
            "hair": hair,
            "skin": skin,
            "outfit": outfit,
            "palette": palette,
            "identity_anchors": anchors,
            "negative_constraints": negatives,
        },
        "required_parts": list(REQUIRED_CHARACTER_ASSET_PARTS),
        "assets": assets,
        "qc_requirements": {
            "format": "PNG",
            "mode": "RGBA",
            "must_contain_visible_pixels": True,
            "must_contain_transparent_pixels": True,
            "no_opaque_background": True,
            "all_required_parts_present": True,
            "identity_reference_review_required": True,
        },
        "limitations": [
            "This brief compiles prompts; it does not generate image pixels.",
            "Every component must be generated or authored from the approved reference.",
            "Transparency and file integrity are machine-checkable; identity fidelity still needs visual QC.",
            "A flattened image cannot reveal occluded pixels or supply hidden joint anatomy.",
        ],
    }
    if output_path is not None:
        destination = Path(output_path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(json.dumps(brief, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return brief


def validate_character_asset_pack(
    manifest_path: str | Path,
    asset_root: str | Path | None = None,
) -> dict[str, Any]:
    """Fail closed unless all required transparent PNG parts and the reference exist."""
    manifest_file = Path(manifest_path).resolve()
    root = Path(asset_root).resolve() if asset_root is not None else manifest_file.parent
    if not manifest_file.is_file():
        raise CharacterAssetPipelineError("character asset manifest does not exist")
    try:
        manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CharacterAssetPipelineError(f"cannot read character asset manifest: {exc}") from exc
    if not isinstance(manifest, dict):
        raise CharacterAssetPipelineError("character asset manifest must be an object")
    character_id = str(manifest.get("character_id", "")).strip()
    if not character_id or manifest.get("identity_lock") is not True:
        raise CharacterAssetPipelineError("character_id and identity_lock=true are required")

    def resolve_asset(value: Any, label: str) -> Path:
        name = str(value or "").strip()
        if not name:
            raise CharacterAssetPipelineError(f"{label} asset path is required")
        path = (root / name).resolve()
        if root != path and root not in path.parents:
            raise CharacterAssetPipelineError(f"{label} asset path escapes the asset directory")
        if not path.is_file():
            raise CharacterAssetPipelineError(f"{label} asset does not exist")
        return path

    reference = resolve_asset(manifest.get("reference_image"), "reference image")
    try:
        with Image.open(reference) as image:
            image.verify()
    except (OSError, ValueError) as exc:
        raise CharacterAssetPipelineError("reference image is not a decodable image") from exc

    raw_assets = manifest.get("assets")
    if not isinstance(raw_assets, list):
        raise CharacterAssetPipelineError("assets must be a list")
    entries: dict[str, dict[str, Any]] = {}
    for entry in raw_assets:
        if not isinstance(entry, dict):
            raise CharacterAssetPipelineError("each asset entry must be an object")
        part_id = str(entry.get("id", "")).strip()
        if not part_id or part_id in entries:
            raise CharacterAssetPipelineError("asset part IDs must be unique and non-empty")
        entries[part_id] = entry
    missing = sorted(set(REQUIRED_CHARACTER_ASSET_PARTS) - set(entries))
    if missing:
        raise CharacterAssetPipelineError("asset pack is incomplete; missing: " + ", ".join(missing))

    checked = []
    for part_id in REQUIRED_CHARACTER_ASSET_PARTS:
        path = resolve_asset(entries[part_id].get("filename"), part_id)
        try:
            with Image.open(path) as image:
                if image.format != "PNG":
                    raise CharacterAssetPipelineError(f"{part_id} must be PNG")
                rgba = image.convert("RGBA")
                if rgba.width < 2 or rgba.height < 2 or rgba.getchannel("A").getbbox() is None:
                    raise CharacterAssetPipelineError(f"{part_id} is empty or fully transparent")
                alpha_min, alpha_max = rgba.getchannel("A").getextrema()
                if alpha_min == 255 or alpha_max == 0:
                    raise CharacterAssetPipelineError(f"{part_id} must contain both transparent and visible pixels")
        except OSError as exc:
            raise CharacterAssetPipelineError(f"{part_id} is not a decodable PNG") from exc
        checked.append(part_id)

    return {
        "character_id": character_id,
        "required_parts": len(REQUIRED_CHARACTER_ASSET_PARTS),
        "assets_checked": len(checked),
        "reference_image_valid": True,
        "complete": True,
        "identity_visual_review": "required_not_automated",
    }


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Validate a UNTRACED transparent character asset pack")
    parser.add_argument("manifest", help="character_asset_brief.json or completed asset manifest")
    parser.add_argument("--asset-root", default=None)
    args = parser.parse_args()
    print(json.dumps(validate_character_asset_pack(args.manifest, args.asset_root), indent=2))


if __name__ == "__main__":
    main()
