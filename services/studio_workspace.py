"""Read-only project library helpers for the UNTRACED production workspace."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}
VIDEO_SUFFIXES = {".mp4", ".mov", ".mkv", ".webm"}


def _read_manifest(path: Path) -> dict[str, Any] | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def list_projects(project_root: str = "projects") -> list[dict[str, Any]]:
    """Return project summaries ordered by last manifest update, newest first."""
    root = Path(project_root)
    if not root.is_dir():
        return []
    summaries: list[dict[str, Any]] = []
    for manifest_path in root.glob("*/project.json"):
        manifest = _read_manifest(manifest_path)
        if manifest is None:
            continue
        folder = manifest_path.parent
        scenes = manifest.get("scenes")
        if not isinstance(scenes, list):
            scenes = []
        images = [
            path for path in (folder / "flow_images").glob("*")
            if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES
        ] if (folder / "flow_images").is_dir() else []
        videos = [
            path for path in [*(folder / "video").glob("*"), *(folder / "exports").glob("*")]
            if path.is_file() and path.suffix.lower() in VIDEO_SUFFIXES
        ]
        summaries.append({
            "project_id": str(manifest.get("project_id") or folder.name),
            "title": str(manifest.get("topic") or folder.name),
            "status": str(manifest.get("status") or "unknown"),
            "scene_count": len(scenes),
            "image_count": len(images),
            "video_count": len(videos),
            "failed_scenes": sum(
                1 for scene in scenes
                if isinstance(scene, dict)
                and str(scene.get("status", "")).lower() in {"failed", "error"}
            ),
            "folder": str(folder),
            "manifest_path": str(manifest_path),
            "updated_at": manifest_path.stat().st_mtime,
        })
    summaries.sort(key=lambda item: item["updated_at"], reverse=True)
    return summaries


def load_project(project_id: str, project_root: str = "projects") -> dict[str, Any]:
    """Load one project manifest by exact folder ID; never create or modify files."""
    clean_id = str(project_id or "").strip()
    if not clean_id or clean_id in {".", ".."} or "/" in clean_id or "\\" in clean_id:
        raise ValueError("Invalid project ID.")
    folder = Path(project_root) / clean_id
    manifest_path = folder / "project.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Project manifest not found for {clean_id}.")
    manifest = _read_manifest(manifest_path)
    if manifest is None:
        raise ValueError(f"Project manifest is unreadable for {clean_id}.")
    expected_id = str(manifest.get("project_id") or clean_id)
    if expected_id != clean_id:
        raise ValueError("Project manifest ID does not match its folder.")
    return manifest
