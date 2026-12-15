"""CPU-only reusable character rig authoring from the owned anatomical 2D engine.

This is the no-provider fallback used at character creation. It creates a valid
16-layer renderer pack from Character Bible text; it does not claim pixel-perfect
likeness to a photographic or user-supplied reference.
"""
from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any, Callable

from PIL import Image, ImageDraw

from untraced_2d_engine.anatomy import build_anatomical_rig
from untraced_2d_engine.color_design import resolve_character_palette
from untraced_2d_engine.character_asset_pipeline import (
    REQUIRED_CHARACTER_ASSET_PARTS,
    validate_character_asset_pack,
)
from untraced_2d_engine.character_rig_preflight import run_character_rig_structural_preflight
from untraced_2d_engine.rig_assembler import (
    build_character_rig_layout,
    render_character_rig_preview,
    validate_assembled_character_rig,
)

AssetLoader = Callable[[str, str], bytes]
AssetSaver = Callable[[str, str, Path, dict[str, Any]], Any]


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_hand(path: Path, skin: tuple[int, int, int], mirror: bool = False) -> None:
    image = Image.new("RGBA", (112, 112), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    palm = (28, 39, 88, 100)
    fingers = [
        (31, 7, 47, 57), (47, 1, 63, 55), (63, 5, 79, 58),
        (79, 16, 94, 59), (12, 43, 43, 67),
    ]
    fill = (*skin, 255)
    draw.rounded_rectangle(palm, radius=19, fill=fill)
    for bounds in fingers:
        draw.rounded_rectangle(bounds, radius=7, fill=fill)
    draw.line((37, 57, 43, 83, 76, 91), fill=fill, width=17)
    if mirror:
        image = image.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    image.save(path, format="PNG")


def _copy_rgba(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(source) as image:
        image.convert("RGBA").save(destination, format="PNG")


def _restore_checkpoint(
    *,
    checkpoint: dict[str, Any],
    kind: str,
    name: str,
    destination: Path,
    asset_loader: AssetLoader | None,
    require_alpha: bool,
) -> bool:
    record = checkpoint.get("reference") if kind == "reference" else (checkpoint.get("rig_parts") or {}).get(name)
    if not isinstance(record, dict) or not record.get("drive_file_id"):
        return False
    if not callable(asset_loader):
        raise ValueError(f"saved {kind} asset {name} needs the private Drive loader")
    data = asset_loader(kind, name)
    expected = str(record.get("sha256") or "")
    actual = hashlib.sha256(data).hexdigest()
    if not expected or actual != expected:
        raise ValueError(f"saved {kind} asset {name} failed SHA-256 verification")
    from io import BytesIO
    destination.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(BytesIO(data)) as source:
        source.load()
        if source.format != "PNG":
            raise ValueError(f"saved {kind} asset {name} is not PNG")
        image = source.convert("RGBA")
        if image.width < 2 or image.height < 2 or image.getchannel("A").getbbox() is None:
            raise ValueError(f"saved {kind} asset {name} is blank")
        alpha_min, alpha_max = image.getchannel("A").getextrema()
        if require_alpha and (alpha_min == 255 or alpha_max == 0):
            raise ValueError(f"saved rig part {name} has invalid transparency")
        image.save(destination, format="PNG")
    return True


def build_cpu_procedural_character_pack(
    profile: dict[str, Any],
    output_dir: str | Path,
    *,
    existing_assets: dict[str, Any] | None = None,
    asset_loader: AssetLoader | None = None,
    on_asset: AssetSaver | None = None,
) -> dict[str, Any]:
    """Build or resume a complete CPU-authored rig pack without image-provider calls."""
    if not isinstance(profile, dict) or profile.get("identity_lock") is not True:
        raise ValueError("an identity-locked Character Bible profile is required")
    character_id = str(profile.get("character_id") or profile.get("id") or "").strip()
    if not character_id:
        raise ValueError("character_id is required")

    text_fields = (
        "description", "face", "hair", "skin_description", "outfit",
        "palette", "identity_anchors", "visual_design_instruction",
    )
    identity_text = " | ".join(
        f"{key}: {profile.get(key)}" for key in text_fields if profile.get(key)
    )
    if not identity_text:
        raise ValueError("Character Bible profile has no visual identity details")

    root = Path(output_dir).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    checkpoint = existing_assets if isinstance(existing_assets, dict) else {}
    reused = 0
    generated = 0
    rig_parts_generated = 0

    # Generate the CPU source anatomy once. Saved Drive layers always win and are
    # restored below; missing layers are filled without overwriting checkpoints.
    palette = resolve_character_palette(identity_text)
    anatomy = build_anatomical_rig(root, character_id, identity_text, palette=palette)
    anatomy_assets = {str(item["id"]): root / str(item["asset"]) for item in anatomy}

    def make_part(part_id: str, destination: Path) -> None:
        nonlocal generated, rig_parts_generated
        source_id = {
            "left_lower_arm": "left_forearm",
            "right_lower_arm": "right_forearm",
            "left_upper_leg": "left_thigh",
            "right_upper_leg": "right_thigh",
            "left_lower_leg": "left_shin",
            "right_lower_leg": "right_shin",
            "eyes": "eyes",
            "mouth": "mouth",
        }.get(part_id, part_id)
        if part_id == "head":
            with Image.open(anatomy_assets["head"]) as face, Image.open(anatomy_assets["hair"]) as hair:
                combined = face.convert("RGBA")
                combined.alpha_composite(hair.convert("RGBA"), (0, 0))
                combined.save(destination, format="PNG")
        elif part_id in {"left_hand", "right_hand"}:
            _write_hand(destination, tuple(palette["skin"]), mirror=part_id.startswith("right"))
        else:
            source = anatomy_assets.get(source_id)
            if source is None or not source.is_file():
                raise ValueError(f"anatomical engine did not produce source layer {source_id}")
            _copy_rgba(source, destination)
        generated += 1
        rig_parts_generated += 1
        if callable(on_asset):
            on_asset("rig_part", part_id, destination, {
                "filename": destination.name, "sha256": _sha(destination),
                "width": Image.open(destination).width, "height": Image.open(destination).height,
            })

    for part_id in REQUIRED_CHARACTER_ASSET_PARTS:
        destination = root / f"{part_id}.png"
        if _restore_checkpoint(
            checkpoint=checkpoint, kind="rig_part", name=part_id,
            destination=destination, asset_loader=asset_loader, require_alpha=True,
        ):
            reused += 1
        elif destination.exists():
            # A local checkpoint from this same run is preserved and reused.
            reused += 1
        else:
            make_part(part_id, destination)

    layout = build_character_rig_layout(character_id, root)
    layout["rig_layout"]["source"] = "CPU procedural anatomical layers from Character Bible"
    layout["rig_layout"]["method"] = "owned_anatomy_engine_v1"
    layout["rig_layout"]["visual_qc_required"] = False
    layout["rig_layout"]["anatomy_qc_guaranteed"] = False

    reference_path = root / "character_reference.png"
    reference_restored = _restore_checkpoint(
        checkpoint=checkpoint, kind="reference", name="character_reference",
        destination=reference_path, asset_loader=asset_loader, require_alpha=False,
    )
    if reference_restored:
        reused += 1
    elif not reference_path.exists():
        render_character_rig_preview(
            character_id, root, layout, reference_path, canvas_size=(512, 768)
        )
        generated += 1
    # A pre-existing local preview is not proof of a Private Drive checkpoint.
    # Upload every locally available reference unless it was explicitly restored
    # from a verified Drive record; the manifest requires that canonical record.
    if not reference_restored and callable(on_asset):
        with Image.open(reference_path) as reference_image:
            reference_width, reference_height = reference_image.size
        on_asset("reference", "character_reference", reference_path, {
            "filename": reference_path.name, "sha256": _sha(reference_path),
            "width": reference_width, "height": reference_height,
        })

    assets = []
    for part_id in REQUIRED_CHARACTER_ASSET_PARTS:
        path = root / f"{part_id}.png"
        assets.append({
            "id": part_id, "filename": path.name, "sha256": _sha(path), "required": True,
        })
    reference_sha = _sha(reference_path)
    manifest = {
        "schema_version": 2,
        "character_id": character_id,
        "identity_lock": True,
        "reference_image": reference_path.name,
        "reference_sha256": reference_sha,
        "assets": [
            {"id": item["id"], "filename": item["filename"], "sha256": item["sha256"]}
            for item in assets
        ],
        "rig": layout["rig"],
        "ik_chains": layout["ik_chains"],
        "rig_layout": layout["rig_layout"],
        "visual_qc": {"status": "skipped", "reason": "cpu_procedural_pack_no_vision_qc", "automated": False},
        "generation_policy": {
            "provider_mode": "cpu_procedural",
            "paid_services_allowed": False,
            "automatic_paid_fallback": False,
            "image_provider_calls": 0,
            "reference_is_exact_user_likeness": False,
            "existing_scene_images_overwritten": False,
        },
    }
    manifest_path = root / "character_asset_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    structural = run_character_rig_structural_preflight(character_id, reference_path, root)
    qc = validate_character_asset_pack(manifest_path, root)
    rig_qc = validate_assembled_character_rig(manifest_path, root)
    qc["rig_manifest"] = rig_qc
    qc["visual_qc"] = manifest["visual_qc"]
    qc["complete"] = bool(qc.get("complete") and rig_qc.get("complete"))
    manifest["structural_preflight"] = structural
    manifest["qc"] = qc
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if callable(on_asset):
        on_asset("manifest", "character_asset_manifest", manifest_path, {
            "filename": manifest_path.name, "sha256": _sha(manifest_path),
            "width": 0, "height": 0,
        })
    return {
        "manifest_path": str(manifest_path),
        "reference_image": str(reference_path),
        "assets_generated": generated,
        "rig_parts_generated": rig_parts_generated,
        "generation_calls": 0,
        "reused_assets": reused,
        "reused_existing_assets": reused,
        "resumed_assets": reused,
        "qc": qc,
        "structural_preflight": structural,
        "provider_mode": "cpu_procedural",
    }
