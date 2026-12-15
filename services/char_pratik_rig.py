"""Strict validation for reusable CHAR_PRATIK transparent rig packs.

This validates assets only; it does not invent missing anatomy or claim that a
flattened reference sheet is a rig. A pack is usable only when all required
layers and its manifest are present and pass image/alpha checks.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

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


def validate_rig_pack(directory: str | Path) -> RigPack:
    root = Path(directory).expanduser().resolve()
    manifest_path = root / MANIFEST_NAME
    if not root.is_dir():
        raise RigPackError(f"Rig pack directory does not exist: {root}")
    if not manifest_path.is_file():
        raise RigPackError("Rig pack manifest.json is missing.")

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RigPackError("Rig pack manifest.json is unreadable or invalid JSON.") from exc

    if not isinstance(manifest, dict):
        raise RigPackError("Rig manifest must be a JSON object.")
    identity = manifest.get("identity")
    declared = manifest.get("parts")
    if not isinstance(identity, str) or not identity.strip():
        raise RigPackError("Rig manifest must declare a non-empty identity.")
    if not isinstance(declared, list) or set(declared) != set(REQUIRED_PARTS) or len(declared) != len(REQUIRED_PARTS):
        raise RigPackError("Rig manifest must declare each of the 16 required parts exactly once.")

    paths: dict[str, Path] = {}
    for part in REQUIRED_PARTS:
        path = root / f"{part}.png"
        if not path.is_file() or path.stat().st_size == 0:
            raise RigPackError(f"Required rig part is missing or empty: {part}.png")
        try:
            with Image.open(path) as image:
                image.verify()
            with Image.open(path) as image:
                if image.format != "PNG" or image.mode != "RGBA":
                    raise RigPackError(f"{part}.png must be a transparent RGBA PNG.")
                if image.width < 32 or image.height < 32:
                    raise RigPackError(f"{part}.png is too small to be a usable rig layer.")
                alpha = image.getchannel("A")
                low, high = alpha.getextrema()
                if low == 255 or high == 0:
                    raise RigPackError(f"{part}.png must contain both transparent and visible pixels.")
        except RigPackError:
            raise
        except Exception as exc:
            raise RigPackError(f"{part}.png is not a valid readable PNG.") from exc
        paths[part] = path

    return RigPack(root=root, parts=paths, identity=identity.strip())
