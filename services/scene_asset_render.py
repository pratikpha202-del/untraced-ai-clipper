"""Materialize planned still-image assets into the Studio's render input folder.

This is a safe hand-off for scene backgrounds only. It does not claim to render
character motion or replace the owned 2D animation pipeline.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any


class SceneAssetRenderHandoffError(ValueError):
    """Raised when a scene asset plan cannot safely be handed to the renderer."""


def prepare_scene_images_from_asset_plan(
    project_folder: str | Path, *, prefer_existing: bool = True
) -> dict[str, Any]:
    """Copy matched still backgrounds into flow_images using manifest scene filenames.

    Existing user-imported Flow images win by default. Only local, readable image
    files recorded in a saved scene_asset_plan.json are eligible. Animation jobs,
    remote handoffs and queued still-image requests are never treated as images.
    """
    root = Path(project_folder).expanduser().resolve()
    manifest_path = root / "project.json"
    plan_path = root / "scene_asset_plan.json"
    if not manifest_path.is_file():
        raise SceneAssetRenderHandoffError("Project manifest is missing.")
    if not plan_path.is_file():
        return {"copied": 0, "kept_existing": 0, "missing": [], "status": "no_plan"}

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SceneAssetRenderHandoffError("Project manifest or scene asset plan is unreadable.") from exc

    scenes = manifest.get("scenes")
    resolved = plan.get("resolved_scenes")
    if not isinstance(scenes, list) or not isinstance(resolved, list):
        raise SceneAssetRenderHandoffError("Scene manifest or resolved asset plan has an invalid structure.")
    if len(scenes) != len(resolved):
        raise SceneAssetRenderHandoffError("Scene asset plan does not match the current scene count.")

    try:
        from PIL import Image, UnidentifiedImageError
    except ImportError as exc:
        raise SceneAssetRenderHandoffError("Pillow is required to validate planned scene images.") from exc

    image_dir = root / "flow_images"
    image_dir.mkdir(parents=True, exist_ok=True)
    copied = 0
    kept_existing = 0
    missing: list[int] = []
    records: list[dict[str, Any]] = []

    for index, (scene, planned) in enumerate(zip(scenes, resolved), start=1):
        filename = Path(str(scene.get("filename") or f"scene_{index:03d}.png")).name
        if not filename or filename in {".", ".."}:
            raise SceneAssetRenderHandoffError(f"Scene {index} has an invalid output filename.")
        destination = (image_dir / filename).resolve()
        if image_dir.resolve() not in destination.parents:
            raise SceneAssetRenderHandoffError(f"Scene {index} output path escapes the render folder.")
        if prefer_existing and destination.is_file():
            kept_existing += 1
            records.append({"scene_number": index, "status": "existing_image_kept", "filename": filename})
            continue

        assets = planned.get("assets") if isinstance(planned, dict) else None
        candidate = next((
            item.get("asset") for item in (assets or [])
            if isinstance(item, dict)
            and item.get("role") == "background"
            and item.get("source") in {"user_drive_library", "licensed_bundle"}
            and isinstance(item.get("asset"), dict)
        ), None)
        source_value = candidate.get("path") if candidate else None
        if not isinstance(source_value, str) or not source_value.strip():
            missing.append(index)
            records.append({"scene_number": index, "status": "no_local_background", "filename": filename})
            continue
        source = Path(source_value).expanduser().resolve()
        if not source.is_file():
            missing.append(index)
            records.append({"scene_number": index, "status": "planned_file_missing", "filename": filename})
            continue
        try:
            with Image.open(source) as image:
                image.verify()
        except (UnidentifiedImageError, OSError) as exc:
            raise SceneAssetRenderHandoffError(f"Scene {index} planned background is not a readable image.") from exc
        if source != destination:
            shutil.copy2(source, destination)
        copied += 1
        records.append({
            "scene_number": index,
            "status": "copied_planned_background",
            "filename": filename,
            "source": str(source),
            "provenance": candidate.get("license_id") or "USER_SUPPLIED_UNVERIFIED",
        })

    report = {
        "schema_version": 1,
        "status": "ready_for_still_image_render" if not missing else "partial_still_image_inputs",
        "copied": copied,
        "kept_existing": kept_existing,
        "missing": missing,
        "scenes": records,
        "note": "Still-image hand-off only; this does not create character animation or certify visual/license quality.",
    }
    (root / "scene_asset_render_handoff.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return report
