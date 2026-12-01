"""Synchronize completed local Flow connector assets from R2 into a Studio project."""
from __future__ import annotations

import json
from pathlib import Path

from services.storage import download_file, storage_configured

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}


def sync_flow_assets(project_folder: str) -> dict:
    """Download a completed Flow connector manifest and its scene images from R2."""
    if not storage_configured():
        raise RuntimeError("R2 storage is not configured in the Studio app.")

    root = Path(project_folder)
    project_id = root.name
    if not project_id or "/" in project_id or "\\" in project_id:
        raise ValueError("Invalid Studio project folder.")

    manifest_key = f"projects/{project_id}/flow_connector_manifest.json"
    manifest_path = root / "exports" / "flow_connector_manifest.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    download_file(manifest_key, str(manifest_path))

    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    if data.get("project_id") != project_id:
        raise ValueError("Cloud Flow manifest does not match the active Studio project.")

    scenes = data.get("scenes")
    if not isinstance(scenes, list) or not scenes:
        raise ValueError("Cloud Flow manifest has no scene list.")

    pending = [
        scene for scene in scenes
        if not isinstance(scene, dict)
        or scene.get("status") != "uploaded"
        or not scene.get("image_key")
    ]
    if pending:
        raise RuntimeError(
            f"Flow connector has {len(pending)} scene(s) not uploaded yet. "
            "Finish or retry the connector run before syncing."
        )

    image_root = root / "flow_images"
    image_root.mkdir(parents=True, exist_ok=True)
    expected_prefix = f"projects/{project_id}/flow_images/"
    downloaded_paths = []
    image_keys = []
    filenames = set()

    for scene in sorted(scenes, key=lambda item: int(item.get("scene", 0))):
        filename = str(scene.get("filename", ""))
        if Path(filename).name != filename or Path(filename).suffix.lower() not in IMAGE_SUFFIXES:
            raise ValueError(f"Invalid scene image filename: {filename!r}")
        if filename in filenames:
            raise ValueError(f"Duplicate scene image filename: {filename}")
        filenames.add(filename)

        image_key = str(scene["image_key"])
        if not image_key.startswith(expected_prefix):
            raise ValueError(f"Unexpected image object key for scene {scene.get('scene')}.")

        local_path = image_root / filename
        download_file(image_key, str(local_path))
        if not local_path.is_file():
            raise RuntimeError(f"R2 download did not create {local_path.name}.")
        downloaded_paths.append(str(local_path))
        image_keys.append(image_key)

    return {
        "project_id": project_id,
        "manifest_key": manifest_key,
        "image_keys": image_keys,
        "image_paths": downloaded_paths,
        "scene_count": len(downloaded_paths),
        "status": data.get("status", "images_uploaded"),
    }
