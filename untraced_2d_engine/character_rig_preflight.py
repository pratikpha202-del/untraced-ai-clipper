"""Quota-free structural preflight for UNTRACED character rig assets.

This validates file integrity and alpha structure before spending any remote vision
QC quota. It is deliberately NOT visual identity/anatomy QC and never approves a
character for animation by itself.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from PIL import Image

from .character_asset_pipeline import REQUIRED_CHARACTER_ASSET_PARTS


class CharacterRigPreflightError(ValueError):
    """A rig pack failed deterministic, local structural validation."""

    def __init__(self, message: str, report: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.report = report or {"status": "failed", "defects": [message]}


def run_character_rig_structural_preflight(
    character_id: str,
    reference_path: str | Path,
    asset_root: str | Path,
) -> dict[str, Any]:
    """Validate all expected PNGs locally without a model/API call.

    The result is only a structural preflight. Identity, face/hair, costume,
    anatomy, joint alignment and scene/video matching still require visual QC.
    """
    character_id = str(character_id or "").strip()
    root = Path(asset_root).expanduser().resolve()
    reference = Path(reference_path).expanduser().resolve()
    defects: list[str] = []
    warnings: list[str] = []
    parts: dict[str, dict[str, Any]] = {}

    if not character_id:
        defects.append("missing_character_id")
    if not reference.is_file():
        defects.append("missing_canonical_reference")
    else:
        try:
            with Image.open(reference) as image:
                image.verify()
            with Image.open(reference) as image:
                if image.format != "PNG" or image.width < 16 or image.height < 16:
                    defects.append("invalid_canonical_reference")
        except Exception:
            defects.append("unreadable_canonical_reference")

    hashes: dict[str, list[str]] = {}
    for part_id in REQUIRED_CHARACTER_ASSET_PARTS:
        path = root / f"{part_id}.png"
        if not path.is_file():
            defects.append(f"missing_part:{part_id}")
            continue
        try:
            with Image.open(path) as source:
                if source.format != "PNG":
                    defects.append(f"not_png:{part_id}")
                    continue
                source.load()
                rgba = source.convert("RGBA")
                if rgba.width < 8 or rgba.height < 8:
                    defects.append(f"part_too_small:{part_id}")
                    continue
                alpha = rgba.getchannel("A")
                alpha_min, alpha_max = alpha.getextrema()
                bbox = alpha.getbbox()
                if alpha_min == 255 or alpha_max == 0 or bbox is None:
                    defects.append(f"invalid_transparency:{part_id}")
                    continue
                visible = sum(1 for value in alpha.getdata() if value > 0)
                total = rgba.width * rgba.height
                visible_ratio = visible / total
                if visible < 8 or visible_ratio > 0.995:
                    defects.append(f"implausible_alpha_mask:{part_id}")
                    continue
                digest_payload = f"{rgba.width}x{rgba.height}:".encode("ascii") + rgba.tobytes()
                digest = hashlib.sha256(digest_payload).hexdigest()
                hashes.setdefault(digest, []).append(part_id)
                left, top, right, bottom = bbox
                parts[part_id] = {
                    "sha256": digest,
                    "width": rgba.width,
                    "height": rgba.height,
                    "visible_pixels": visible,
                    "visible_ratio": round(visible_ratio, 6),
                    "alpha_bbox": [left, top, right, bottom],
                }
        except Exception:
            defects.append(f"unreadable_png:{part_id}")

    for same_hash_parts in hashes.values():
        if len(same_hash_parts) > 1:
            warnings.append("identical_part_files:" + ",".join(sorted(same_hash_parts)))

    report = {
        "schema_version": 1,
        "character_id": character_id,
        "status": "passed" if not defects else "failed",
        "scope": "local_structural_preflight_only",
        "parts_expected": len(REQUIRED_CHARACTER_ASSET_PARTS),
        "parts_validated": len(parts),
        "parts": parts,
        "defects": defects,
        "warnings": warnings,
        "visual_identity_verified": False,
        "anatomy_verified": False,
        "joint_alignment_verified": False,
        "animation_approved": False,
        "required_next_gate": "independent_visual_qc",
        "remote_calls": 0,
        "paid_services_used": False,
    }
    if defects:
        raise CharacterRigPreflightError(
            "Character rig failed quota-free structural preflight: " + "; ".join(defects),
            report,
        )
    return report
