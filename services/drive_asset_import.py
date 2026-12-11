"""Safely stage user-selected Google Drive image assets into a Studio project."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from services.google_drive import get_file_metadata, download_file

IMAGE_MIME_SUFFIXES = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "image/gif": ".gif",
}
MAX_ASSET_BYTES = 25 * 1024 * 1024
MAX_BATCH_BYTES = 100 * 1024 * 1024
MAX_ASSETS_PER_BATCH = 30


def _safe_name(value: str) -> str:
    name = Path(str(value or "asset")).name
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._")
    return (name or "asset")[:100]


def _role(name: str) -> str:
    lower = name.lower()
    if any(word in lower for word in ("background", "backdrop", "environment", "bg_")):
        return "background_reference"
    if any(word in lower for word in ("character", "rig", "pose", "actor", "portrait")):
        return "character_reference"
    if any(word in lower for word in ("effect", "fx", "particle", "smoke", "light")):
        return "effect_reference"
    return "visual_reference"


def import_selected_assets(
    selected_assets: list[dict[str, Any]],
    project_folder: str,
    session: dict,
    config: dict[str, str],
) -> dict[str, Any]:
    """Download and validate selected raster images; never modify source Drive files."""
    root = Path(project_folder).resolve()
    if not root.is_dir() or not (root / "project.json").is_file():
        raise ValueError("Create or open a Studio project before importing Drive assets.")
    if not isinstance(selected_assets, list) or not selected_assets:
        raise ValueError("Select at least one Drive image asset.")
    if len(selected_assets) > MAX_ASSETS_PER_BATCH:
        raise ValueError(f"Select no more than {MAX_ASSETS_PER_BATCH} assets per import.")

    target_root = (root / "assets" / "drive_library").resolve()
    if root not in target_root.parents:
        raise ValueError("Invalid project asset destination.")
    target_root.mkdir(parents=True, exist_ok=True)

    manifest_path = target_root / "drive_assets_manifest.json"
    existing: dict[str, dict[str, Any]] = {}
    if manifest_path.is_file():
        try:
            prior = json.loads(manifest_path.read_text(encoding="utf-8"))
            existing = {
                str(item["drive_file_id"]): item
                for item in prior.get("assets", [])
                if isinstance(item, dict) and item.get("drive_file_id")
            }
        except (OSError, ValueError, TypeError):
            raise RuntimeError("Existing Drive asset manifest is unreadable; refusing to overwrite it.")

    imported: list[dict[str, Any]] = []
    total_bytes = 0
    skipped: list[dict[str, str]] = []
    folder_id = str(session.get("google_drive_selected_library_folder_id") or "")

    for selected in selected_assets:
        file_id = str(selected.get("id") or "").strip()
        if not file_id or "/" in file_id or "\\" in file_id:
            skipped.append({"name": str(selected.get("name") or "unknown"), "reason": "invalid_file_id"})
            continue
        metadata = get_file_metadata(file_id, session, config)
        if metadata.get("trashed"):
            skipped.append({"name": str(metadata.get("name") or file_id), "reason": "trashed"})
            continue
        mime = str(metadata.get("mimeType") or "")
        suffix = IMAGE_MIME_SUFFIXES.get(mime)
        if not suffix:
            skipped.append({"name": str(metadata.get("name") or file_id), "reason": "unsupported_type"})
            continue
        parents = metadata.get("parents") or []
        if folder_id and folder_id not in parents:
            skipped.append({"name": str(metadata.get("name") or file_id), "reason": "not_in_selected_folder"})
            continue
        try:
            size = int(metadata.get("size") or selected.get("size") or 0)
        except (TypeError, ValueError):
            size = 0
        if size <= 0 or size > MAX_ASSET_BYTES:
            skipped.append({"name": str(metadata.get("name") or file_id), "reason": "size_missing_or_over_25mb"})
            continue
        if total_bytes + size > MAX_BATCH_BYTES:
            skipped.append({"name": str(metadata.get("name") or file_id), "reason": "batch_limit_100mb"})
            continue
        if file_id in existing and (target_root / Path(existing[file_id]["local_path"]).name).is_file():
            imported.append(existing[file_id])
            total_bytes += size
            continue

        source_name = _safe_name(str(metadata.get("name") or selected.get("name") or "asset"))
        stem = Path(source_name).stem[:70] or "asset"
        digest = hashlib.sha256(file_id.encode("utf-8")).hexdigest()[:12]
        filename = f"{stem}_{digest}{suffix}"
        destination = target_root / filename
        temporary = target_root / (filename + ".part")
        try:
            download_file(file_id, str(temporary), session, config)
            actual_size = temporary.stat().st_size
            if actual_size <= 0 or actual_size > MAX_ASSET_BYTES or actual_size != size:
                raise ValueError("Downloaded file size did not match Drive metadata or safety limits.")
            from PIL import Image
            with Image.open(temporary) as image:
                image.verify()
                width, height = image.size
            temporary.replace(destination)
        except Exception:
            temporary.unlink(missing_ok=True)
            destination.unlink(missing_ok=True)
            raise

        record = {
            "drive_file_id": file_id,
            "name": source_name,
            "mime_type": mime,
            "bytes": actual_size,
            "width": width,
            "height": height,
            "role": _role(source_name),
            "local_path": str(destination.relative_to(root)),
            "web_view_link": str(metadata.get("webViewLink") or ""),
            "source_folder_id": folder_id,
        }
        existing[file_id] = record
        imported.append(record)
        total_bytes += actual_size

    manifest = {
        "schema_version": 1,
        "source": "google_drive",
        "project_id": root.name,
        "assets": list(existing.values()),
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    project_manifest_path = root / "project.json"
    project_manifest = json.loads(project_manifest_path.read_text(encoding="utf-8"))
    project_manifest["library_assets_manifest"] = str(manifest_path.relative_to(root))
    project_manifest["library_asset_count"] = len(existing)
    project_manifest_path.write_text(
        json.dumps(project_manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return {
        "imported": imported,
        "skipped": skipped,
        "total_assets": len(existing),
        "downloaded_bytes": total_bytes,
        "manifest_path": str(manifest_path),
    }
