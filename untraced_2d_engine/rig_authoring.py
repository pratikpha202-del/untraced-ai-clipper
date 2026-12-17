"""Offline atlas-to-rig authoring for identity-locked UNTRACED characters.
The atlas must already contain separated transparent parts; a flattened illustration
cannot reveal occluded pixels, so hidden areas must be reconstructed before rigging.
"""
from __future__ import annotations
import json
from pathlib import Path
from typing import Any
from PIL import Image

class RigAuthoringError(ValueError):
    """Invalid atlas or rig specification."""

def _rect(value: Any, label: str, size: tuple[int, int]) -> tuple[int, int, int, int]:
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        raise RigAuthoringError(f"{label} must be [x, y, width, height]")
    try:
        x, y, w, h = (int(v) for v in value)
    except (TypeError, ValueError) as exc:
        raise RigAuthoringError(f"{label} values must be integers") from exc
    if x < 0 or y < 0 or w < 1 or h < 1 or x + w > size[0] or y + h > size[1]:
        raise RigAuthoringError(f"{label} is outside the atlas bounds")
    return x, y, w, h

def build_character_rig(atlas_path: str | Path, spec_path: str | Path,
                        output_dir: str | Path) -> dict[str, Any]:
    """Crop atlas rectangles into PNG layers and emit a reusable character rig."""
    atlas_file, spec_file = Path(atlas_path).resolve(), Path(spec_path).resolve()
    if not atlas_file.is_file() or not spec_file.is_file():
        raise RigAuthoringError("atlas image and rig spec must both exist")
    try:
        spec = json.loads(spec_file.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise RigAuthoringError(f"invalid rig spec JSON: {exc}") from exc
    character_id = str(spec.get("character_id", "")).strip()
    if not character_id:
        raise RigAuthoringError("character_id is required")
    with Image.open(atlas_file) as source:
        atlas = source.convert("RGBA")
    # A flattened RGB/opaque illustration cannot be safely cut into articulated
    # sprites: every crop would carry the same background and create hard boxes.
    # Require a genuinely transparent atlas before accepting any rig spec.
    alpha_min, alpha_max = atlas.getchannel("A").getextrema()
    if alpha_min == 255:
        raise RigAuthoringError(
            "atlas has no transparent pixels; provide separated transparent PNG parts, "
            "not a flattened character image"
        )
    origin = spec.get("origin", [atlas.width / 2, atlas.height / 2])
    if not isinstance(origin, (list, tuple)) or len(origin) != 2:
        raise RigAuthoringError("origin must be [x, y]")
    try:
        ox, oy = float(origin[0]), float(origin[1])
    except (TypeError, ValueError) as exc:
        raise RigAuthoringError("origin values must be numeric") from exc
    if not (0 <= ox <= atlas.width and 0 <= oy <= atlas.height):
        raise RigAuthoringError("origin must be inside the atlas")
    parts = spec.get("parts")
    if not isinstance(parts, list) or not parts:
        raise RigAuthoringError("parts must be a non-empty list")
    out = Path(output_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    seen: set[str] = set()
    rig = []
    for part in parts:
        if not isinstance(part, dict):
            raise RigAuthoringError("each part must be an object")
        pid = str(part.get("id", "")).strip()
        if not pid or pid in seen:
            raise RigAuthoringError("part ids must be unique and non-empty")
        seen.add(pid)
        base = _rect(part.get("rect"), f"{pid}.rect", atlas.size)
        states = part.get("states") or {}
        if not isinstance(states, dict):
            raise RigAuthoringError(f"{pid}.states must be an object")
        rects = {"default": base}
        for state, rect in states.items():
            if not str(state).strip():
                raise RigAuthoringError(f"{pid} has an empty state name")
            rects[str(state)] = _rect(rect, f"{pid}.states.{state}", atlas.size)
        x, y, w, h = base
        pivot = part.get("pivot")
        if pivot is not None:
            if not isinstance(pivot, (list, tuple)) or len(pivot) != 2:
                raise RigAuthoringError(f"{pid}.pivot must be [x, y]")
            try:
                px, py = float(pivot[0]), float(pivot[1])
            except (TypeError, ValueError) as exc:
                raise RigAuthoringError(f"{pid}.pivot must be numeric") from exc
            if not (0 <= px <= w and 0 <= py <= h):
                raise RigAuthoringError(f"{pid}.pivot must be inside its cropped part")
            ax, ay, local_pivot = x + px, y + py, [px, py]
        else:
            ax, ay, local_pivot = x + w / 2, y + h / 2, None
        def save_crop(rect: tuple[int, int, int, int], filename: str) -> str:
            sx, sy, sw, sh = rect
            atlas.crop((sx, sy, sx + sw, sy + sh)).save(out / filename)
            return filename
        asset = save_crop(base, f"{pid}.png")
        entry = {"id": pid, "asset": asset, "x": ax - ox, "y": ay - oy,
                 "scale": 1, "rotation": 0, "opacity": 1}
        if local_pivot is not None:
            entry["pivot"] = local_pivot
        parent = part.get("parent")
        if parent is not None:
            parent_id = str(parent).strip()
            if not parent_id or parent_id == pid:
                raise RigAuthoringError(f"{pid}.parent must reference a different rig part")
            entry["parent"] = parent_id
        if states:
            state_assets = {name: save_crop(rect, f"{pid}_{name}.png")
                            for name, rect in rects.items()}
            entry["states"] = state_assets
            entry["asset"] = state_assets.get("default", next(iter(state_assets.values())))
        rig.append(entry)
    rig_ids = {entry["id"] for entry in rig}
    for entry in rig:
        parent_id = entry.get("parent")
        if parent_id is not None and parent_id not in rig_ids:
            raise RigAuthoringError(f"{entry['id']}.parent references unknown part: {parent_id}")
    parent_map = {entry["id"]: entry.get("parent") for entry in rig}
    for part_id in parent_map:
        visited: set[str] = set()
        cursor = part_id
        while cursor is not None:
            if cursor in visited:
                raise RigAuthoringError(f"rig parent cycle includes part: {cursor}")
            visited.add(cursor)
            cursor = parent_map.get(cursor)
    character = {"character_id": character_id, "identity_lock": True,
                 "source_atlas_size": list(atlas.size), "origin": [ox, oy], "rig": rig}
    manifest = out / "character.json"
    manifest.write_text(json.dumps(character, indent=2) + "\n", encoding="utf-8")
    return {"character": character, "manifest": str(manifest), "parts": len(rig)}


DEFAULT_REQUIRED_RIG_PARTS = frozenset({
    "head", "torso",
    "left_upper_arm", "left_lower_arm", "left_hand",
    "right_upper_arm", "right_lower_arm", "right_hand",
    "left_upper_leg", "left_lower_leg", "left_foot",
    "right_upper_leg", "right_lower_leg", "right_foot",
    "eyes", "mouth",
})

def validate_character_rig_manifest(
    manifest_path: str | Path,
    asset_root: str | Path | None = None,
    required_parts: set[str] | frozenset[str] = DEFAULT_REQUIRED_RIG_PARTS,
) -> dict[str, Any]:
    """Fail closed unless a complete, identity-locked rig references real PNG layers.

    This validates authored assets; it does not segment or invent hidden pixels from
    a flattened scene. The caller must provide the actual generated transparent parts.
    """
    manifest_file = Path(manifest_path).resolve()
    root = Path(asset_root).resolve() if asset_root is not None else manifest_file.parent
    if not manifest_file.is_file():
        raise RigAuthoringError("character rig manifest does not exist")
    try:
        character = json.loads(manifest_file.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise RigAuthoringError(f"invalid character rig manifest JSON: {exc}") from exc
    character_id = str(character.get("character_id", "")).strip()
    if not character_id or character.get("identity_lock") is not True:
        raise RigAuthoringError("character_id and identity_lock=true are required")
    rig = character.get("rig")
    if not isinstance(rig, list) or not rig:
        raise RigAuthoringError("rig must contain character part entries")
    entries: dict[str, dict[str, Any]] = {}
    for entry in rig:
        if not isinstance(entry, dict):
            raise RigAuthoringError("every rig part must be an object")
        part_id = str(entry.get("id", "")).strip()
        if not part_id or part_id in entries:
            raise RigAuthoringError("rig part ids must be unique and non-empty")
        entries[part_id] = entry
    missing = sorted(set(required_parts) - set(entries))
    if missing:
        raise RigAuthoringError("rig is incomplete; missing required parts: " + ", ".join(missing))

    checked_assets: set[str] = set()
    def check_asset(relative: Any, part_id: str) -> None:
        name = str(relative or "").strip()
        if not name:
            raise RigAuthoringError(f"{part_id} has an empty asset path")
        asset = (root / name).resolve()
        if root != asset and root not in asset.parents:
            raise RigAuthoringError(f"{part_id} asset path escapes the rig asset directory")
        if not asset.is_file() or asset.suffix.lower() != ".png":
            raise RigAuthoringError(f"{part_id} asset must be an existing PNG inside the rig asset directory")
        try:
            with Image.open(asset) as source:
                if source.format != "PNG":
                    raise RigAuthoringError(f"{part_id} asset is not a PNG image")
                rgba = source.convert("RGBA")
                if rgba.width < 2 or rgba.height < 2 or rgba.getchannel("A").getbbox() is None:
                    raise RigAuthoringError(f"{part_id} asset is empty or fully transparent")
        except OSError as exc:
            raise RigAuthoringError(f"{part_id} asset cannot be decoded as PNG") from exc
        checked_assets.add(name)

    for part_id, entry in entries.items():
        check_asset(entry.get("asset"), part_id)
        states = entry.get("states") or {}
        if not isinstance(states, dict):
            raise RigAuthoringError(f"{part_id}.states must be an object")
        for state, asset_name in states.items():
            check_asset(asset_name, f"{part_id}.{state}")
    return {
        "character_id": character_id,
        "parts": len(entries),
        "required_parts": len(required_parts),
        "assets_checked": len(checked_assets),
        "complete": True,
    }

def main() -> None:
    import argparse
    parser = argparse.ArgumentParser(description="Prepare an offline UNTRACED 2D character rig from a transparent atlas")
    parser.add_argument("atlas")
    parser.add_argument("spec")
    parser.add_argument("--output", default="character_rig")
    args = parser.parse_args()
    print(json.dumps(build_character_rig(args.atlas, args.spec, args.output), indent=2))

if __name__ == "__main__":
    main()
