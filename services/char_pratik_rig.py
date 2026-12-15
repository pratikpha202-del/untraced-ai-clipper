"""Strict validation for reusable CHAR_PRATIK transparent rig packs.

Accepts the asset-manifest shape produced by character_asset_pipeline.py.
This validates assets only; it does not generate missing anatomy or turn a
flattened reference sheet into independent layers.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image

REQUIRED_PARTS = (
    "head", "torso",
    "left_upper_arm", "left_lower_arm", "left_hand",
    "right_upper_arm", "right_lower_arm", "right_hand",
    "left_upper_leg", "left_lower_leg", "left_foot",
    "right_upper_leg", "right_lower_leg", "right_foot",
    "eyes", "mouth",
)
MANIFEST_NAME = "manifest.json"


@dataclass(frozen=True)
class RigPack:
    root: Path
    parts: dict[str, Path]
    identity: str


class RigPackError(ValueError):
    """Raised when a rig pack is incomplete or unsafe to render."""


def _manifest_parts(manifest: dict[str, Any]) -> tuple[str, list[tuple[str, str]]]:
    identity = str(manifest.get("character_id") or manifest.get("identity") or "").strip()
    if not identity:
        raise RigPackError("Rig manifest must declare character_id.")
    if manifest.get("identity_lock", True) is not True:
        raise RigPackError("Rig manifest must keep identity_lock=true.")

    assets = manifest.get("assets")
    if isinstance(assets, list):
        entries: list[tuple[str, str]] = []
        for item in assets:
            if not isinstance(item, dict):
                raise RigPackError("Every rig asset entry must be an object.")
            entries.append((str(item.get("id", "")).strip(), str(item.get("filename", "")).strip()))
        return identity, entries

    declared = manifest.get("parts")
    if isinstance(declared, list):
        return identity, [(str(part).strip(), f"{str(part).strip()}.png") for part in declared]
    raise RigPackError("Rig manifest must contain an assets list or parts list.")


def validate_rig_pack(directory: str | Path) -> RigPack:
    root = Path(directory).expanduser().resolve()
    manifest_path = root / MANIFEST_NAME
    if not root.is_dir():
        raise RigPackError("Rig pack directory does not exist.")
    if not manifest_path.is_file():
        raise RigPackError("Rig pack manifest.json is missing.")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RigPackError("Rig pack manifest.json is unreadable or invalid JSON.") from exc
    if not isinstance(manifest, dict):
        raise RigPackError("Rig manifest must be a JSON object.")

    identity, entries = _manifest_parts(manifest)
    ids = [part_id for part_id, _ in entries]
    if len(ids) != len(REQUIRED_PARTS) or set(ids) != set(REQUIRED_PARTS):
        raise RigPackError("Rig manifest must declare each of the 16 required parts exactly once.")

    paths: dict[str, Path] = {}
    for part_id, filename in entries:
        candidate = (root / filename).resolve()
        if root != candidate.parent and root not in candidate.parents:
            raise RigPackError(f"{part_id} asset path escapes the rig directory.")
        if candidate.suffix.lower() != ".png" or not candidate.is_file() or candidate.stat().st_size == 0:
            raise RigPackError(f"Required rig part is missing or invalid: {part_id}.png")
        try:
            with Image.open(candidate) as image:
                image.verify()
            with Image.open(candidate) as image:
                if image.format != "PNG" or image.mode != "RGBA":
                    raise RigPackError(f"{part_id}.png must be a transparent RGBA PNG.")
                if image.width < 32 or image.height < 32:
                    raise RigPackError(f"{part_id}.png is too small to be a usable rig layer.")
                low, high = image.getchannel("A").getextrema()
                if low == 255 or high == 0:
                    raise RigPackError(f"{part_id}.png must contain both transparent and visible pixels.")
        except RigPackError:
            raise
        except Exception as exc:
            raise RigPackError(f"{part_id}.png is not a valid readable PNG.") from exc
        paths[part_id] = candidate

    return RigPack(root=root, parts=paths, identity=identity)
