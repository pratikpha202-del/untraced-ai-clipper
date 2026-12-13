"""Automatic, zero-paid character reference and rig-asset generation orchestration.

The provider is injected by the runtime. This module never asks for a user reference
image, never performs paid fallback, and fails closed when generated files are not
valid transparent PNG layers. It does not claim that a prompt-only brief is an asset.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Callable

from PIL import Image, ImageDraw

from .rig_assembler import build_character_rig_layout, validate_assembled_character_rig, RigAssemblyError
from .character_rig_preflight import run_character_rig_structural_preflight
from .character_asset_pipeline import (
    REQUIRED_CHARACTER_ASSET_PARTS,
    CharacterAssetPipelineError,
    _PART_GUIDANCE,
    _profile_text,
    validate_character_asset_pack,
)

ImageGenerator = Callable[..., bytes]


def _fit_prompt_section(value: str, limit: int) -> str:
    """Bound optional Character Bible text without exceeding provider prompt limits."""
    text = " ".join(str(value).split())
    if len(text) <= limit:
        return text
    clipped = text[:limit].rsplit(" ", 1)[0].rstrip(" ,;:")
    return clipped + "…"


def build_reference_sheet_prompt(profile: dict[str, Any]) -> str:
    """Create a canonical full-body turnaround prompt within the provider's 2048-char limit."""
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

    # Keep the production-critical pose/view instructions intact; trim only the
    # variable Bible detail fields so long bios cannot fail provider validation.
    fixed = (
        "Create the canonical production character model/reference sheet for reusable "
        "2D anime animation. Plain clean light neutral background, no obscuring props, "
        "no text, labels or watermark. Show the SAME character in front view, three-quarter view "
        "and side views, full body, neutral relaxed anatomical pose, hands and feet visible, "
        "plus a clear face close-up. Keep identical face, eye spacing, hair silhouette, "
        "skin tone, body proportions, costume, accessories and palette across views. "
        "Professional hand-drawn 2D anime model sheet, clean line art, readable shapes."
    )
    identity_budget = 2048 - len(fixed) - len(f" Character ID: {character_id}. LOCKED CANON: .")
    identity_budget = max(160, min(identity_budget, 1150))
    identity = _fit_prompt_section(identity, identity_budget)
    prompt = f"{fixed} Character ID: {character_id}. LOCKED CANON: {identity}."
    negatives = _profile_text(profile, "negative_constraints")
    if negatives:
        negative_budget = max(0, 2048 - len(prompt) - len(" Forbidden changes: ."))
        if negative_budget:
            prompt += f" Forbidden changes: {_fit_prompt_section(negatives, min(negative_budget, 260))}."
    if len(prompt) > 2048:
        prompt = prompt[:2047].rstrip() + "…"
    return prompt


def _remove_edge_connected_neutral_background(image: Image.Image, *, threshold: int = 64) -> Image.Image:
    """Remove only a stable, edge-connected flat background from an opaque rig PNG.

    Image generators sometimes ignore the requested light-neutral canvas and return
    a uniformly tinted (or dark) background. Hue/brightness alone cannot distinguish
    that background from foreground, so use strict corner agreement, a clean outer
    border, and edge-connected colour matching. This never removes isolated interior
    pixels that merely resemble the background. Ambiguous/gradient borders fail closed.
    """
    rgba = image.convert("RGBA")
    rgb = rgba.convert("RGB")
    width, height = rgb.size
    if width < 4 or height < 4:
        raise CharacterAssetPipelineError("rig part is too small for safe background separation")

    corner_points = ((0, 0), (width - 1, 0), (0, height - 1), (width - 1, height - 1))
    corners = [rgb.getpixel(point) for point in corner_points]
    background_color = tuple(
        (sorted(color[channel] for color in corners)[1]
         + sorted(color[channel] for color in corners)[2]) // 2
        for channel in range(3)
    )

    def matches_background(color: tuple[int, int, int]) -> bool:
        return max(abs(color[channel] - background_color[channel]) for channel in range(3)) <= threshold

    if any(not matches_background(color) for color in corners):
        raise CharacterAssetPipelineError(
            "opaque rig output has no stable uniform background; refusing unsafe cutout"
        )

    # Do not require every border pixel to be background: image models can add
    # isolated edge artifacts or let a tiny component touch an edge. Flood-fill
    # only background-coloured pixels connected to the agreeing corners below.
    # Any non-matching edge pixel is preserved as foreground, never erased.
    candidate = Image.new("L", (width, height), 255)
    candidate_pixels = candidate.load()
    for y in range(height):
        for x in range(width):
            if matches_background(rgb.getpixel((x, y))):
                candidate_pixels[x, y] = 0

    matte_value = 128
    for point in corner_points:
        ImageDraw.floodfill(candidate, point, matte_value, thresh=0)

    matte_pixels = candidate.load()
    alpha = Image.new("L", (width, height), 255)
    alpha_pixels = alpha.load()
    removed = 0
    for y in range(height):
        for x in range(width):
            if matte_pixels[x, y] == matte_value:
                alpha_pixels[x, y] = 0
                removed += 1
    total = width * height
    foreground = total - removed

    # Tiny isolated details (eyes, mouth, fingers) can occupy far below 0.15%
    # of the canvas; retain a small absolute floor while rejecting empty masks.
    minimum_foreground = max(8, int(total * 0.00002))
    minimum_removed = max(16, int(total * 0.001))
    if removed < minimum_removed or foreground < minimum_foreground:
        raise CharacterAssetPipelineError(
            "background separation produced an implausible foreground mask "
            f"(foreground={foreground}/{total}, minimum={minimum_foreground}, "
            f"removed={removed}/{total}, minimum_removed={minimum_removed})"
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
                try:
                    image = _remove_edge_connected_neutral_background(image)
                except CharacterAssetPipelineError as exc:
                    raise CharacterAssetPipelineError(f"{destination.name}: {exc}") from exc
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
    existing_assets: dict[str, Any] | None = None,
    asset_loader: Callable[[str, str], bytes] | None = None,
    on_asset: Callable[[str, str, Path, dict[str, Any]], Any] | None = None,
    qc_supervisor: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Generate or resume a reference-locked 16-part pack with per-file checkpoints.

    Saved Drive assets are downloaded and hash-verified instead of regenerated.
    Newly validated files are passed to on_asset immediately, so an interrupted
    workflow can resume without spending another generation call or duplicating files.
    """
    if not callable(image_generator):
        raise CharacterAssetPipelineError("a configured free image-only generator is required")
    if not isinstance(profile, dict) or profile.get("identity_lock") is not True:
        raise CharacterAssetPipelineError("a locked Character Bible profile is required")
    character_id = str(profile.get("character_id") or profile.get("id") or "").strip()
    if not character_id:
        raise CharacterAssetPipelineError("character_id (or id) is required")
    checkpoint = existing_assets if isinstance(existing_assets, dict) else {}
    root = Path(output_dir).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    generation_calls = 0

    def restore_or_generate(kind: str, name: str, destination: Path, prompt: str, *, require_alpha: bool):
        nonlocal generation_calls
        saved = checkpoint.get("reference") if kind == "reference" else (checkpoint.get("rig_parts") or {}).get(name)
        if saved and saved.get("drive_file_id"):
            if not callable(asset_loader):
                raise CharacterAssetPipelineError(f"saved {kind} asset {name} cannot be resumed without a private Drive loader")
            data = asset_loader(kind, name)
            expected = str(saved.get("sha256") or "")
            actual = hashlib.sha256(data).hexdigest()
            if not expected or actual != expected:
                raise CharacterAssetPipelineError(f"saved {kind} asset {name} failed SHA-256 checkpoint verification")
            from io import BytesIO
            try:
                with Image.open(BytesIO(data)) as source:
                    source.load()
                    if source.format != "PNG":
                        raise CharacterAssetPipelineError(f"saved {kind} asset {name} is not a PNG")
                    restored = source.convert("RGBA")
                    if restored.width < 2 or restored.height < 2 or restored.getchannel("A").getbbox() is None:
                        raise CharacterAssetPipelineError(f"saved {kind} asset {name} is blank")
                    alpha_min, alpha_max = restored.getchannel("A").getextrema()
                    if require_alpha and (alpha_min == 255 or alpha_max == 0):
                        raise CharacterAssetPipelineError(f"saved rig part {name} has no genuine transparency")
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    destination.write_bytes(data)
            except CharacterAssetPipelineError:
                raise
            except Exception as exc:
                raise CharacterAssetPipelineError(f"saved {kind} asset {name} could not be decoded: {exc}") from exc
            return {"filename": destination.name, "sha256": actual, "width": restored.width, "height": restored.height}
        reference = None if kind == "reference" else reference_path
        generation_calls += 1
        try:
            data = image_generator(prompt=prompt, reference_image=reference)
        except Exception as provider_error:
            # Cloudflare Workers AI can reject a prompt/reference combination with
            # moderation code 3030. Retry this one asset once with a concise,
            # neutral asset-only prompt; keep the canonical reference attached.
            detail = str(provider_error).lower()
            if not any(marker in detail for marker in ("3030", "flagged", "moderation")):
                raise
            safe_prompt = (
                "Create one clean, harmless 2D anime animation illustration asset "
                "matching the provided fictional character reference. "
                f"Isolated component: {name}. "
                "Show only the requested design element, fully inside the canvas, "
                "centered, with clear simple shapes and consistent colors. "
                "Use a plain flat light-gray background RGB(245,245,245), "
                "no text, symbols, scenery, extra objects, dramatic effects, "
                "violence, injury, or realistic photography. "
                "This is a fictional educational animation character asset."
            )
            generation_calls += 1
            data = image_generator(prompt=safe_prompt, reference_image=reference)
        try:
            info = _write_png(data, destination, require_alpha=require_alpha)
        except CharacterAssetPipelineError as exc:
            # Image models occasionally ignore a neutral-background instruction.
            # Retry only this recoverable segmentation failure once with a targeted
            # corrective prompt; never weaken the cutout checks or checkpoint a bad PNG.
            if not require_alpha or "background" not in str(exc).lower():
                raise
            correction = (
                " CRITICAL CORRECTION: regenerate the SAME isolated component and locked "
                "identity. Fit the complete component fully inside the canvas with a wide "
                "clean margin. Every empty pixel, all four corners and the full outer border "
                "must be one flat solid RGB(245,245,245) (#F5F5F5). No gradient, shadow, "
                "vignette, texture, glow, scenery or color variation. Do not crop the part."
            )
            # Keep the beginning (character identity) and ending (component-specific
            # instructions), trimming only the middle optional detail. The retry itself
            # must obey the same strict Workers AI 2048-character limit as the first call.
            available = 2048 - len(correction)
            tail_length = min(700, len(prompt) // 2, available // 2)
            head_length = available - tail_length
            retry_prompt = prompt[:head_length] + prompt[-tail_length:] + correction
            if len(retry_prompt) > 2048:
                raise CharacterAssetPipelineError("corrective image prompt exceeded the 2048-character provider limit")
            data = image_generator(prompt=retry_prompt, reference_image=reference)
            generation_calls += 1
            info = _write_png(data, destination, require_alpha=require_alpha)
        if callable(on_asset):
            on_asset(kind, name, destination, info)
        return info

    reference_path = root / "character_reference.png"
    reference_info = restore_or_generate(
        "reference", "character_reference", reference_path,
        build_reference_sheet_prompt(profile), require_alpha=False
    )

    assets_by_id = {}
    part_prompts = {}
    identity = " | ".join(
        f"{key}: {_profile_text(profile, key)}"
        for key in ("description", "face", "hair", "skin_description", "outfit", "palette", "identity_anchors")
        if _profile_text(profile, key)
    )
    negatives = _profile_text(profile, "negative_constraints")
    for part_id in REQUIRED_CHARACTER_ASSET_PARTS:
        # Workers AI enforces a strict 2048-character prompt ceiling. Character
        # Bible descriptions can be much longer than the reference-sheet prompt,
        # so reserve space for the complete rig instructions and trim only
        # optional identity/negative detail before sending the request.
        prefix = (
            "Create ONE isolated 2D anime rig component as a clean production cutout. "
            "The entire canvas background MUST be a single perfectly flat opaque solid RGB "
            "(245,245,245), hex #F5F5F5, identical in all four corners and every border pixel. "
            "The background must fill every pixel not occupied by the component. Do not use "
            "transparent/checkerboard backgrounds, gradients, vignettes, lighting falloff, "
            "texture, noise, floor, horizon, cast shadows, glow, border, frame, or scenery. "
            "Keep the component separated from all canvas edges by a wide clean margin. "
            "Use the attached canonical character reference as the only visual source of truth. "
            f"Character ID: {character_id}. Locked identity: "
        )
        suffix = (
            f". Component: {part_id}. {_PART_GUIDANCE[part_id]}. Match face, hair, skin, "
            "costume, proportions, line art and palette exactly. Keep the entire component "
            "inside the canvas; scale small components (eyes, mouth, hands) up so they remain "
            "clearly visible. Include joint overlap padding where needed. "
            "No text, labels, watermark, extra body parts, or background objects."
        )
        negative_reserve = min(len(negatives), 220) + (len(" Forbidden changes: .") if negatives else 0)
        identity_budget = max(0, 2048 - len(prefix) - len(suffix) - negative_reserve)
        identity_text = _fit_prompt_section(identity, identity_budget)
        prompt = prefix + identity_text + suffix
        if negatives:
            negative_budget = max(0, 2048 - len(prompt) - len(" Forbidden changes: ."))
            if negative_budget:
                prompt += f" Forbidden changes: {_fit_prompt_section(negatives, negative_budget)}."
        # Keep the provider contract explicit even if future part guidance grows.
        if len(prompt) > 2048:
            prompt = _fit_prompt_section(prompt, 2048)
        part_prompts[part_id] = prompt
        destination = root / f"{part_id}.png"
        info = restore_or_generate("rig_part", part_id, destination, prompt, require_alpha=True)
        assets_by_id[part_id] = {"id": part_id, **info, "required": True}

    # Visual QC was explicitly disabled as a production gate by the user.
    # Keep deterministic file/alpha/rig-structure checks; do not call a vision model.
    rig_layout = build_character_rig_layout(character_id, root)
    structural_preflight = run_character_rig_structural_preflight(
        character_id, reference_path, root
    )
    visual_qc = {
        "status": "skipped",
        "reason": "disabled_by_user",
        "automated": False,
    }
    assets = [assets_by_id[part_id] for part_id in REQUIRED_CHARACTER_ASSET_PARTS]
    manifest = {
        "schema_version": 2,
        "character_id": character_id,
        "identity_lock": True,
        "reference_image": reference_path.name,
        "reference_sha256": reference_info["sha256"],
        "assets": [{"id": item["id"], "filename": item["filename"], "sha256": item["sha256"]} for item in assets],
        "rig": rig_layout["rig"],
        "ik_chains": rig_layout["ik_chains"],
        "rig_layout": rig_layout["rig_layout"],
        "visual_qc": visual_qc,
        "structural_preflight": structural_preflight,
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
    rig_qc = validate_assembled_character_rig(manifest_path, root)
    qc["rig_manifest"] = rig_qc
    qc["visual_qc"] = visual_qc
    qc["complete"] = bool(qc.get("complete") and rig_qc.get("complete"))
    saved_manifest = checkpoint.get("manifest")
    manifest_sha = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
    if saved_manifest and saved_manifest.get("drive_file_id"):
        saved_manifest_sha = str(saved_manifest.get("sha256") or "")
        if saved_manifest_sha == manifest_sha:
            pass
        elif callable(on_asset):
            # A targeted QC correction changes one or more rig-part hashes. Save
            # the matching manifest as a new private checkpoint; the storage
            # layer permits this only while the pack is non-ready/manual-review.
            on_asset("manifest", "character_asset_manifest", manifest_path, {
                "filename": manifest_path.name, "sha256": manifest_sha,
                "width": 0, "height": 0,
            })
        else:
            raise CharacterAssetPipelineError("saved character asset manifest does not match the restored rig files")
    elif callable(on_asset):
        on_asset("manifest", "character_asset_manifest", manifest_path, {
            "filename": manifest_path.name, "sha256": manifest_sha,
            "width": 0, "height": 0,
        })
    return {
        "manifest_path": str(manifest_path), "reference_image": str(reference_path),
        "assets_generated": len(assets), "qc": qc, "generation_calls": generation_calls,
        "resumed_assets": sum(1 for saved in [checkpoint.get("reference"), *(checkpoint.get("rig_parts") or {}).values()] if saved and saved.get("drive_file_id")),
        "structural_preflight": structural_preflight,
    }

def _profiles_from_saved_character_bible(character_bible: dict[str, Any]) -> list[dict[str, Any]]:
    """Adapt the Cloudflare production Character Bible to the engine's locked profile schema."""
    if not isinstance(character_bible, dict):
        raise CharacterAssetPipelineError("saved Character Bible must be an object")
    characters = character_bible.get("characters")
    if not isinstance(characters, list):
        raise CharacterAssetPipelineError("saved Character Bible must contain a characters list")
    profiles = []
    seen = set()
    for item in characters:
        if not isinstance(item, dict):
            raise CharacterAssetPipelineError("every saved character must be an object")
        character_id = str(item.get("character_id") or item.get("id") or "").strip()
        display_name = str(item.get("display_name") or item.get("name") or character_id).strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", character_id):
            raise CharacterAssetPipelineError("saved Character Bible character IDs must be safe ASCII slugs (1–64 characters)")
        if character_id in seen:
            raise CharacterAssetPipelineError("saved Character Bible character IDs must be unique")
        seen.add(character_id)
        face_hair = _profile_text(item, "face_and_hair") or _profile_text(item, "face")
        description = " | ".join(value for value in (
            _profile_text(item, "age_range"), _profile_text(item, "role"),
            _profile_text(item, "body_and_posture"), _profile_text(item, "personality_and_expression"),
        ) if value)
        outfit = _profile_text(item, "fixed_costume") or _profile_text(item, "outfit")
        anchors = _profile_text(item, "distinctive_details") or _profile_text(item, "identity_anchors")
        profile = {
            "character_id": character_id,
            "display_name": display_name,
            "identity_lock": True,
            "description": description or face_hair or outfit,
            "face": face_hair,
            "hair": _profile_text(item, "hair") or face_hair,
            "skin_description": _profile_text(item, "skin_description") or _profile_text(item, "skin_tone"),
            "outfit": outfit,
            "palette": _profile_text(item, "palette") or _profile_text(character_bible, "visual_style"),
            "identity_anchors": anchors,
            "visual_design_instruction": _profile_text(character_bible, "visual_style"),
            "negative_constraints": _profile_text(item, "negative_constraints") or _profile_text(character_bible, "global_negative_prompt"),
        }
        if not any(profile[key] for key in ("description", "face", "hair", "outfit", "identity_anchors")):
            raise CharacterAssetPipelineError(f"saved Character Bible character {character_id} has no visual identity description")
        profiles.append(profile)
    return profiles


def generate_character_asset_packs_from_bible(
    character_bible: dict[str, Any],
    output_dir: str | Path,
    *,
    image_generator: ImageGenerator | None = None,
    existing_assets: dict[str, Any] | None = None,
    asset_loader: Callable[[str, str, str], bytes] | None = None,
    on_asset: Callable[[str, str, str, Path, dict[str, Any]], Any] | None = None,
    qc_supervisor: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Resolve saved packs first, then build missing packs with the CPU anatomy engine.

    The production path deliberately does not call an image provider for new rigs.
    image_generator remains an optional compatibility argument for older callers.
    """
    from untraced_2d_engine.procedural_character_pack import build_cpu_procedural_character_pack

    profiles = _profiles_from_saved_character_bible(character_bible)
    root = Path(output_dir).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    packs = []
    for profile in profiles:
        character_id = profile["character_id"]
        checkpoint = (existing_assets or {}).get(character_id, {})
        saved_manifest = checkpoint.get("manifest") or {}
        if checkpoint.get("status") == "ready" and saved_manifest.get("drive_file_id"):
            packs.append({
                "character_id": character_id,
                "display_name": profile["display_name"],
                "status": "ready",
                "assets_generated": len(REQUIRED_CHARACTER_ASSET_PARTS),
                "generation_calls": 0,
                "resumed_assets": 0,
                "reused_existing_assets": 17,
                "skipped_existing_ready": True,
                "provider_mode": "private_drive_reuse",
                "qc": {"complete": True, "visual_qc": "previously_passed"},
            })
            continue
        character_root = root / character_id
        loader = (
            (lambda kind, name: asset_loader(character_id, kind, name))
            if callable(asset_loader) else None
        )
        saver = (
            (lambda kind, name, path, info: on_asset(character_id, kind, name, path, info))
            if callable(on_asset) else None
        )
        result = build_cpu_procedural_character_pack(
            profile, character_root, existing_assets=checkpoint,
            asset_loader=loader, on_asset=saver,
        )
        packs.append({
            "character_id": character_id,
            "display_name": profile["display_name"],
            "status": "ready" if result.get("qc", {}).get("complete") else "manual_review",
            **result,
        })
    return {
        "status": "generated" if packs else "no_named_characters",
        "character_count": len(profiles),
        "character_packs": packs,
        "generation_calls": 0,
        "reused_existing_assets": sum(int(pack.get("reused_assets", 0)) for pack in packs),
        "provider_mode": "private_drive_then_cpu_procedural",
        "paid_services_allowed": False,
        "user_reference_required": False,
    }


def generate_story_character_asset_packs(
    raw_script: str,
    scenes: list[dict[str, Any]],
    output_dir: str | Path,
    *,
    image_generator: ImageGenerator,
    qc_supervisor: Callable[..., dict[str, Any]] | None = None,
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
            profile, character_root, image_generator=image_generator, qc_supervisor=qc_supervisor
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
