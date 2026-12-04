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
        if states:
            state_assets = {name: save_crop(rect, f"{pid}_{name}.png")
                            for name, rect in rects.items()}
            entry["states"] = state_assets
            entry["asset"] = state_assets.get("default", next(iter(state_assets.values())))
        rig.append(entry)
    character = {"character_id": character_id, "identity_lock": True,
                 "source_atlas_size": list(atlas.size), "origin": [ox, oy], "rig": rig}
    manifest = out / "character.json"
    manifest.write_text(json.dumps(character, indent=2) + "\n", encoding="utf-8")
    return {"character": character, "manifest": str(manifest), "parts": len(rig)}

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
