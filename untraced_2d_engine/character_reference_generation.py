"""Reference-only checkpoint stage for the UNTRACED 2D character pipeline.

The full-resolution canonical reference is retained for rig authoring. A separate
448px preview is checkpointed for FLUX.2 Klein scene conditioning (which requires
all input images to be smaller than 512x512). No rig parts or manifests are created.
"""
from __future__ import annotations

import hashlib
from io import BytesIO
from pathlib import Path
from typing import Any, Callable

from PIL import Image

from .character_asset_pipeline import CharacterAssetPipelineError
from .character_auto_generation import (
    _profiles_from_saved_character_bible,
    _write_png,
    build_reference_sheet_prompt,
)

ReferenceGenerator = Callable[..., bytes]


def _png_info(path: Path) -> dict[str, Any]:
    data = path.read_bytes()
    with Image.open(BytesIO(data)) as image:
        image.load()
        if image.format != "PNG" or image.width < 2 or image.height < 2:
            raise CharacterAssetPipelineError("canonical character reference must be a valid PNG")
        if image.getchannel("A").getbbox() is None:
            raise CharacterAssetPipelineError("canonical character reference is blank")
        return {
            "filename": path.name,
            "sha256": hashlib.sha256(data).hexdigest(),
            "width": image.width,
            "height": image.height,
        }


def _create_reference_preview(source_path: Path, preview_path: Path) -> dict[str, Any]:
    """Create a distinct, small FLUX.2 reference input without degrading the canonical sheet."""
    with Image.open(source_path) as source:
        source.load()
        original = source.convert("RGBA")
        preview_path.parent.mkdir(parents=True, exist_ok=True)
        info = None
        for edge in (448, 384, 320, 256):
            image = original.copy()
            image.thumbnail((edge, edge), Image.Resampling.LANCZOS)
            image.save(preview_path, format="PNG", optimize=True)
            info = _png_info(preview_path)
            if preview_path.stat().st_size <= 1_400_000:
                break
        if preview_path.stat().st_size > 1_400_000:
            raise CharacterAssetPipelineError("reference preview exceeds the safe FLUX.2 input size")
    if info["width"] >= 512 or info["height"] >= 512:
        raise CharacterAssetPipelineError("reference preview must remain smaller than 512x512")
    return info


def _restore_png(
    character_id: str,
    asset_type: str,
    asset_name: str,
    record: dict[str, Any],
    destination: Path,
    asset_loader: Callable[[str, str, str], bytes],
) -> dict[str, Any]:
    data = asset_loader(character_id, asset_type, asset_name)
    expected = str(record.get("sha256") or "")
    actual = hashlib.sha256(data).hexdigest()
    if not expected or actual != expected:
        raise CharacterAssetPipelineError(
            f"saved {asset_type} for {character_id} failed SHA-256 checkpoint verification"
        )
    try:
        with Image.open(BytesIO(data)) as image:
            image.load()
            if image.format != "PNG" or image.width < 2 or image.height < 2:
                raise CharacterAssetPipelineError(f"saved {asset_type} for {character_id} is not a valid PNG")
            if image.getchannel("A").getbbox() is None:
                raise CharacterAssetPipelineError(f"saved {asset_type} for {character_id} is blank")
    except CharacterAssetPipelineError:
        raise
    except Exception as exc:
        raise CharacterAssetPipelineError(f"saved {asset_type} for {character_id} cannot be decoded: {exc}") from exc
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(data)
    return _png_info(destination)


def generate_character_references_from_bible(
    character_bible: dict[str, Any],
    output_dir: str | Path,
    *,
    image_generator: ReferenceGenerator,
    existing_assets: dict[str, Any] | None = None,
    asset_loader: Callable[[str, str, str], bytes] | None = None,
    on_asset: Callable[[str, str, str, Path, dict[str, Any]], Any] | None = None,
) -> dict[str, Any]:
    """Generate/restore canonical references and small scene-input previews per character."""
    if not callable(image_generator):
        raise CharacterAssetPipelineError("a configured free image-only generator is required")
    profiles = _profiles_from_saved_character_bible(character_bible)
    root = Path(output_dir).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    results = []

    for profile in profiles:
        character_id = profile["character_id"]
        checkpoint = (existing_assets or {}).get(character_id, {})
        saved_reference = checkpoint.get("reference") or {}
        saved_preview = checkpoint.get("reference_preview") or {}
        character_root = root / character_id
        reference_path = character_root / "character_reference.png"
        preview_path = character_root / "character_reference_preview.png"
        reference_path.parent.mkdir(parents=True, exist_ok=True)

        if saved_reference.get("drive_file_id"):
            if not callable(asset_loader):
                raise CharacterAssetPipelineError(
                    f"saved reference for {character_id} cannot resume without a private Drive loader"
                )
            reference_info = _restore_png(
                character_id, "reference", "character_reference",
                saved_reference, reference_path, asset_loader
            )
            resumed = True
        else:
            data = image_generator(prompt=build_reference_sheet_prompt(profile), reference_image=None)
            _write_png(data, reference_path, require_alpha=False)
            reference_info = _png_info(reference_path)
            if callable(on_asset):
                on_asset(character_id, "reference", "character_reference", reference_path, reference_info)
            resumed = False

        if saved_preview.get("drive_file_id"):
            if not callable(asset_loader):
                raise CharacterAssetPipelineError(
                    f"saved reference preview for {character_id} cannot resume without a private Drive loader"
                )
            preview_info = _restore_png(
                character_id, "reference_preview", "character_reference_preview",
                saved_preview, preview_path, asset_loader
            )
            if preview_info["width"] >= 512 or preview_info["height"] >= 512:
                preview_info = _create_reference_preview(reference_path, preview_path)
                if callable(on_asset):
                    on_asset(character_id, "reference_preview", "character_reference_preview", preview_path, preview_info)
        else:
            preview_info = _create_reference_preview(reference_path, preview_path)
            if callable(on_asset):
                on_asset(character_id, "reference_preview", "character_reference_preview", preview_path, preview_info)

        results.append({
            "character_id": character_id,
            "display_name": profile["display_name"],
            "status": "ready",
            "reference": reference_info,
            "reference_preview": preview_info,
            "resumed": resumed,
            "generation_calls": 0 if resumed else 1,
        })

    return {
        "status": "ready" if results else "no_named_characters",
        "character_count": len(profiles),
        "character_references": results,
        "generation_calls": sum(item["generation_calls"] for item in results),
        "rig_parts_generated": 0,
        "manifest_generated": False,
        "storage_policy": "private_google_drive_checkpoint_required",
        "paid_services_allowed": False,
        "user_reference_required": False,
    }
