"""Read-only character reference inventory for a Studio project."""
from __future__ import annotations

from pathlib import Path
from typing import Any

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}


def inspect_character_library(
    project: dict[str, Any],
    project_folder: str | Path,
) -> dict[str, Any]:
    """Report reference paths, file presence and scene usage without changing assets."""
    if not isinstance(project, dict):
        raise ValueError("Project manifest must be an object.")
    characters = project.get("characters")
    if not isinstance(characters, dict):
        return {"characters": [], "character_count": 0, "reference_count": 0,
                "missing_count": 0, "duplicate_count": 0}

    root = Path(project_folder).expanduser().resolve()
    scenes = project.get("scenes")
    if not isinstance(scenes, list):
        scenes = []
    usage: dict[str, int] = {}
    for scene in scenes:
        if not isinstance(scene, dict):
            continue
        ids = scene.get("character_ids")
        if not isinstance(ids, list):
            ids = scene.get("characters") if isinstance(scene.get("characters"), list) else []
        for character_id in ids:
            usage[str(character_id)] = usage.get(str(character_id), 0) + 1

    rows = []
    seen_paths: set[str] = set()
    duplicate_count = 0
    missing_count = 0
    reference_count = 0
    for raw_id, definition in characters.items():
        character_id = str(raw_id)
        if not isinstance(definition, dict):
            definition = {}
        refs = definition.get("reference_images")
        if not isinstance(refs, list):
            refs = []
        ref_rows = []
        for raw_ref in refs:
            reference_count += 1
            relative = str(raw_ref or "").strip()
            status = "invalid"
            if relative:
                candidate = (root / relative).resolve()
                try:
                    candidate.relative_to(root)
                    if candidate.suffix.lower() not in IMAGE_SUFFIXES:
                        status = "unsupported_type"
                    elif candidate.is_file():
                        status = "available"
                    else:
                        status = "missing"
                except (OSError, ValueError):
                    status = "unsafe_path"
            if status == "missing":
                missing_count += 1
            if status == "available":
                normalized = str(candidate)
                if normalized in seen_paths:
                    duplicate_count += 1
                seen_paths.add(normalized)
            ref_rows.append({"path": relative, "status": status})
        rows.append({
            "character_id": character_id,
            "description": str(definition.get("description", "")),
            "continuity_notes": str(definition.get("continuity_notes", "")),
            "scene_usage": usage.get(character_id, 0),
            "references": ref_rows,
            "reference_count": len(ref_rows),
            "available_count": sum(1 for ref in ref_rows if ref["status"] == "available"),
            "missing_count": sum(1 for ref in ref_rows if ref["status"] != "available"),
        })
    return {
        "characters": rows,
        "character_count": len(rows),
        "reference_count": reference_count,
        "missing_count": missing_count,
        "duplicate_count": duplicate_count,
    }
