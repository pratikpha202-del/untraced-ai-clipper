"""Automatic, zero-paid character reference and rig-asset generation orchestration.

The provider is injected by the runtime. This module never asks for a user reference
image, never performs paid fallback, and fails closed when generated files are not
valid transparent PNG layers. It does not claim that a prompt-only brief is an asset.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Callable

from PIL import Image, ImageDraw

from .character_asset_pipeline import (
    REQUIRED_CHARACTER_ASSET_PARTS,
    CharacterAssetPipelineError,
    _PART_GUIDANCE,
    _profile_text,
    validate_character_asset_pack,
)

ImageGenerator = Callable[..., bytes]


def build_reference_sheet_prompt(profile: dict[str, Any]) -> str:
    """Create a canonical full-body turnaround prompt from the Character Bible."""
    if not isinstance(profile, dict):
        raise CharacterAssetPipelineError("character profile must be an object")
    character_id = str(profile.get("character_id") or profile.get("id") or "").strip()
    if not character_id:
        raise CharacterAssetPipelineError("character_id (or id) is required")
    if profile.get("identity_lock") is not True:
        raise CharacterAssetPipelineError("identity_lock=true is required")
    identity = " | ".join(
        f"{label}: {value}" for label, key in (
            ("Description", "description"), ("Face", "face"), ("Hair", "hair"),
            ("Skin", "skin_description"), ("Outfit", "outfit"),
            ("Palette", "palette"), ("Identity anchors", "identity_anchors"),
            ("Visual design direction", "visual_design_instruction"),
        ) if (value := _profile_text(profile, key))
    )
    if not identity:
        raise CharacterAssetPipelineError("profile must contain a usable visual identity description")
    negatives = _profile_text(profile, "negative_constraints")
    prompt = (
        "Create the canonical production character model/reference sheet for a reusable "
        "2D anime animation. Plain clean light neutral background, no props obscuring the "
        "body, no text, no labels, no watermark. Show the SAME character in a consistent "
        "front view, three-quarter view and side view, full body, neutral relaxed anatomical "
        "pose, hands visible, feet visible, plus a clear face close-up. Keep views on one "
        "coherent sheet with identical face, eye spacing, hair silhouette, skin tone, "
        "body proportions, costume construction, accessories and palette. "
        f"Character ID: {character_id}. LOCKED CANON: {identity}. "
        "Professional hand-drawn 2D anime model sheet, clean line art, readable shapes, "
        "consistent construction, production reference quality."
    )
    if negatives:
        prompt += f" Forbidden changes: {negatives}."
    return prompt


def _remove_edge_connected_neutral_background(image: Image.Image, *, threshold: int = 34) -> Image.Image:
    """Create a conservative binary alpha matte from a flat, light neutral backdrop.

    Only neutral background connected to the canvas border is removed. This is not
    semantic segmentation: non-neutral or ambiguous backgrounds fail closed, and
    the resulting part still requires identity/visual QC before production use.
    """
    rgba = image.convert("RGBA")
    rgb = rgba.convert("RGB")
    width, height = rgb.size
    if width < 4 or height < 4:
        raise CharacterAssetPipelineError("rig part is too small for safe background separation")

    corner_points = ((0, 0), (width - 1, 0), (0, height - 1), (width - 1, height - 1))
    corners = [rgb.getpixel(point) for point in corner_points]
    for color in corners:
        if min(color) < 150 or max(color) - min(color) > 42:
            raise CharacterAssetPipelineError(
                "opaque rig output has no clearly neutral light background; refusing unsafe cutout"
            )
    if max(max(abs(corners[i][channel] - corners[j][channel]) for channel in range(3))
           for i in range(4) for j in range(i + 1, 4)) > 48:
        raise CharacterAssetPipelineError(
            "rig background is uneven or ambiguous; refusing automatic background removal"
        )

    matte_source = rgb.copy()
    sentinel = (1, 2, 3)
    for point in corner_points:
        if matte_source.getpixel(point) != sentinel:
            ImageDraw.floodfill(matte_source, point, sentinel, thresh=threshold)

    original_pixels = rgb.load()
    matte_pixels = matte_source.load()
    alpha = Image.new("L", (width, height), 255)
    alpha_pixels = alpha.load()
    removed = 0
    for y in range(height):
        for x in range(width):
            if matte_pixels[x, y] == sentinel:
                alpha_pixels[x, y] = 0
                removed += 1
    total = width * height
    if removed < max(16, int(total * 0.01)) or removed > int(total * 0.98):
        raise CharacterAssetPipelineError(
            "neutral-background separation produced an implausible foreground mask"
        )
    output = rgba.copy()
    output.putalpha(alpha)
    return output


def _write_png(data: bytes, destination: Path, *, require_alpha: bool) -> dict[str, Any]:
    if not isinstance(data, (bytes, bytearray)) or not data:
        raise CharacterAssetPipelineError(f"image generator returned no bytes for {destination.name}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        from io import BytesIO
        with Image.open(BytesIO(data)) as source:
            source.load()
            if source.format != "PNG":
                raise CharacterAssetPipelineError(f"{destination.name} must be generated as PNG")
            image = source.convert("RGBA")
            if image.width < 2 or image.height < 2 or image.getchannel("A").getbbox() is None:
                raise CharacterAssetPipelineError(f"{destination.name} is blank")
            alpha_min, alpha_max = image.getchannel("A").getextrema()
            if require_alpha and alpha_min == 255:
                image = _remove_edge_connected_neutral_background(image)
                alpha_min, alpha_max = image.getchannel("A").getextrema()
            if require_alpha and (alpha_min == 255 or alpha_max == 0):
                raise CharacterAssetPipelineError(
                    f"{destination.name} lacks genuine transparent and visible pixels after safe background separation"
                )
            image.save(destination, format="PNG")
    except CharacterAssetPipelineError:
        raise
    except Exception as exc:
        raise CharacterAssetPipelineError(f"cannot decode generated PNG {destination.name}: {exc}") from exc
    digest = hashlib.sha256(destination.read_bytes()).hexdigest()
    return {"filename": destination.name, "sha256": digest, "width": image.width, "height": image.height}


def generate_character_asset_pack(
    profile: dict[str, Any],
    output_dir: str | Path,
    *,
    image_generator: ImageGenerator,
) -> dict[str, Any]:
    """Generate a reference sheet then all 16 isolated transparent parts.

    image_generator(prompt=..., reference_image=...) must use an already-approved
    free image-generation route. The first call receives reference_image=None; all
    part calls receive the newly generated canonical reference path. No caller-supplied
    reference image is accepted by this API.
    """
    if not callable(image_generator):
        raise CharacterAssetPipelineError("a configured free image-only generator is required")
    if not isinstance(profile, dict) or profile.get("identity_lock") is not True:
        raise CharacterAssetPipelineError("a locked Character Bible profile is required")
    character_id = str(profile.get("character_id") or profile.get("id") or "").strip()
    if not character_id:
        raise CharacterAssetPipelineError("character_id (or id) is required")
    root = Path(output_dir).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)

    reference_path = root / "character_reference.png"
    reference_bytes = image_generator(prompt=build_reference_sheet_prompt(profile), reference_image=None)
    reference_info = _write_png(reference_bytes, reference_path, require_alpha=False)

    assets = []
    identity = " | ".join(
        f"{key}: {_profile_text(profile, key)}"
        for key in ("description", "face", "hair", "skin_description", "outfit", "palette", "identity_anchors")
        if _profile_text(profile, key)
    )
    negatives = _profile_text(profile, "negative_constraints")
    for part_id in REQUIRED_CHARACTER_ASSET_PARTS:
        prompt = (
            "Create ONE isolated 2D anime rig component on a genuinely transparent RGBA "
            "background. Use the attached canonical character reference as the visual "
            f"source of truth. Character ID: {character_id}. Locked identity: {identity}. "
            f"Component: {part_id}. {_PART_GUIDANCE[part_id]}. Match face, hair, skin, "
            "costume, proportions, line art and palette exactly. Include joint overlap "
            "padding where needed. No background, floor, shadow, text or watermark."
        )
        if negatives:
            prompt += f" Forbidden changes: {negatives}."
        data = image_generator(prompt=prompt, reference_image=reference_path)
        info = _write_png(data, root / f"{part_id}.png", require_alpha=True)
        assets.append({"id": part_id, **info, "required": True})

    manifest = {
        "schema_version": 1,
        "character_id": character_id,
        "identity_lock": True,
        "reference_image": reference_path.name,
        "reference_sha256": reference_info["sha256"],
        "assets": [{"id": item["id"], "filename": item["filename"], "sha256": item["sha256"]} for item in assets],
        "generation_policy": {
            "provider_mode": "free_image_only",
            "paid_services_allowed": False,
            "automatic_paid_fallback": False,
            "user_reference_required": False,
            "existing_scene_images_overwritten": False,
        },
    }
    manifest_path = root / "character_asset_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    qc = validate_character_asset_pack(manifest_path, root)
    return {"manifest_path": str(manifest_path), "reference_image": str(reference_path),
            "assets_generated": len(assets), "qc": qc, "generation_calls": 1 + len(assets)}

def generate_story_character_asset_packs(
    raw_script: str,
    scenes: list[dict[str, Any]],
    output_dir: str | Path,
    *,
    image_generator: ImageGenerator,
) -> dict[str, Any]:
    """Generate one canonical reference and a 16-part rig pack for every story character.

    Cast and scene totals come from this script's parsed content. There is no fixed
    48-scene assumption and no user-supplied reference image. The same canonical
    reference is passed to every rig-part generation call for that character.
    """
    from .story_character_bible import derive_story_character_bible

    if not callable(image_generator):
        raise CharacterAssetPipelineError("a configured free image-only generator is required")
    bible = derive_story_character_bible(raw_script, scenes)
    root = Path(output_dir).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    bible_path = root / "character_bible.json"
    bible_path.write_text(json.dumps(bible, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    packs = []
    for profile in bible["characters"]:
        character_root = root / profile["character_id"]
        result = generate_character_asset_pack(
            profile, character_root, image_generator=image_generator
        )
        packs.append({
            "character_id": profile["character_id"],
            "display_name": profile["display_name"],
            **result,
        })
    return {
        "status": "generated" if packs else "no_named_characters",
        "scene_count": bible["scene_count"],
        "character_count": bible["character_count"],
        "character_bible": str(bible_path),
        "character_packs": packs,
        "generation_calls": sum(pack["generation_calls"] for pack in packs),
        "paid_services_allowed": False,
        "user_reference_required": False,
    }
