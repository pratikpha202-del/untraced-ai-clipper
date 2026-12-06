"""Reference-only checkpoint stage for the UNTRACED 2D character pipeline.

This deliberately stops after one canonical PNG per Character Bible entry.
It never creates rig parts or manifests; those remain a post-scene-QC stage.
"""
from __future__ import annotations

import hashlib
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


def _normalize_reference_png(path: Path) -> dict[str, Any]:
    """Keep reference sheets below FLUX.2 Klein's strict 512px input limit."""
    from PIL import Image
    with Image.open(path) as source:
        source.load()
        image = source.convert("RGBA")
        if image.width > 448 or image.height > 448:
            image.thumbnail((448, 448), Image.Resampling.LANCZOS)
            image.save(path, format="PNG", optimize=True)
    data = path.read_bytes()
    with Image.open(path) as check:
        check.load()
        return {
            "filename": path.name,
            "sha256": hashlib.sha256(data).hexdigest(),
            "width": check.width,
            "height": check.height,
        }



def generate_character_references_from_bible(
    character_bible: dict[str, Any],
    output_dir: str | Path,
    *,
    image_generator: ReferenceGenerator,
    existing_assets: dict[str, Any] | None = None,
    asset_loader: Callable[[str, str, str], bytes] | None = None,
    on_asset: Callable[[str, str, str, Path, dict[str, Any]], Any] | None = None,
) -> dict[str, Any]:
    """Generate/restore and immediately checkpoint exactly one reference per character."""
    if not callable(image_generator):
        raise CharacterAssetPipelineError("a configured free image-only generator is required")
    profiles = _profiles_from_saved_character_bible(character_bible)
    root = Path(output_dir).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    results = []

    for profile in profiles:
        character_id = profile["character_id"]
        saved = (existing_assets or {}).get(character_id, {}).get("reference") or {}
        destination = root / character_id / "character_reference.png"
        destination.parent.mkdir(parents=True, exist_ok=True)
        resumed = False

        if saved.get("drive_file_id"):
            if not callable(asset_loader):
                raise CharacterAssetPipelineError(
                    f"saved reference for {character_id} cannot resume without a private Drive loader"
                )
            data = asset_loader(character_id, "reference", "character_reference")
            expected = str(saved.get("sha256") or "")
            actual = hashlib.sha256(data).hexdigest()
            if not expected or actual != expected:
                raise CharacterAssetPipelineError(
                    f"saved reference for {character_id} failed SHA-256 checkpoint verification"
                )
            from io import BytesIO
            try:
                with Image.open(BytesIO(data)) as source:
                    source.load()
                    if source.format != "PNG" or source.width < 2 or source.height < 2:
                        raise CharacterAssetPipelineError(f"saved reference for {character_id} is not a valid PNG")
                    image = source.convert("RGBA")
                    if image.getchannel("A").getbbox() is None:
                        raise CharacterAssetPipelineError(f"saved reference for {character_id} is blank")
                    destination.write_bytes(data)
            except CharacterAssetPipelineError:
                raise
            except Exception as exc:
                raise CharacterAssetPipelineError(f"saved reference for {character_id} cannot be decoded: {exc}") from exc
            info = _normalize_reference_png(destination)
            if info["sha256"] != actual and callable(on_asset):
                on_asset(character_id, "reference", "character_reference", destination, info)
            resumed = True
        else:
            data = image_generator(prompt=build_reference_sheet_prompt(profile), reference_image=None)
            _write_png(data, destination, require_alpha=False)
            info = _normalize_reference_png(destination)
            if callable(on_asset):
                on_asset(character_id, "reference", "character_reference", destination, info)

        results.append({
            "character_id": character_id,
            "display_name": profile["display_name"],
            "status": "ready",
            "reference": info,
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
