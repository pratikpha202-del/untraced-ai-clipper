"""Read-only readiness and project inventory for the UNTRACED Studio dashboard.

This module reports what the current app runtime can actually access. It never
starts jobs, changes project manifests, or claims external providers are live.
"""
from __future__ import annotations

import glob
import importlib.util
import json
import os
import shutil
from pathlib import Path
from typing import Any


def _setting_available(name: str) -> bool:
    if os.getenv(name):
        return True
    try:
        import streamlit as st
        return bool(st.secrets.get(name))
    except Exception:
        return False


def _module_available(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def scan_projects(project_root: str = "projects") -> dict[str, Any]:
    """Summarize readable project manifests without modifying any project files."""
    manifests = sorted(
        glob.glob(str(Path(project_root) / "*" / "project.json")),
        key=lambda path: os.path.getmtime(path),
        reverse=True,
    )
    summary = {
        "total": 0,
        "with_script": 0,
        "with_scenes": 0,
        "with_images": 0,
        "with_video": 0,
        "failed_scenes": 0,
        "unreadable_manifests": 0,
        "recent": [],
    }
    for manifest_path in manifests:
        folder = Path(manifest_path).parent
        try:
            manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
            if not isinstance(manifest, dict):
                raise ValueError("manifest root must be an object")
        except (OSError, UnicodeError, json.JSONDecodeError, ValueError):
            summary["unreadable_manifests"] += 1
            continue

        scenes = manifest.get("scenes") or []
        if not isinstance(scenes, list):
            scenes = []
        script_exists = (folder / "scripts" / "narration.txt").is_file()
        image_files = [
            *glob.glob(str(folder / "flow_images" / "*.png")),
            *glob.glob(str(folder / "flow_images" / "*.jpg")),
            *glob.glob(str(folder / "flow_images" / "*.jpeg")),
            *glob.glob(str(folder / "flow_images" / "*.webp")),
        ]
        video_files = [
            *glob.glob(str(folder / "video" / "*.mp4")),
            *glob.glob(str(folder / "exports" / "*.mp4")),
        ]
        failed_scenes = sum(
            1 for scene in scenes
            if isinstance(scene, dict) and str(scene.get("status", "")).lower() in {"failed", "error"}
        )
        summary["total"] += 1
        summary["with_script"] += int(script_exists)
        summary["with_scenes"] += int(bool(scenes))
        summary["with_images"] += int(bool(image_files))
        summary["with_video"] += int(bool(video_files))
        summary["failed_scenes"] += failed_scenes
        if len(summary["recent"]) < 5:
            summary["recent"].append({
                "project_id": str(manifest.get("project_id") or folder.name),
                "title": str(manifest.get("topic") or folder.name),
                "status": str(manifest.get("status") or "unknown"),
                "scene_count": len(scenes),
                "has_script": script_exists,
                "image_count": len(image_files),
                "video_count": len(video_files),
                "failed_scenes": failed_scenes,
            })
    return summary


def build_readiness_report(project_root: str = "projects") -> dict[str, Any]:
    """Return capability checks and a read-only inventory for the current runtime."""
    ffmpeg = bool(shutil.which("ffmpeg"))
    ffprobe = bool(shutil.which("ffprobe"))
    r2 = all(_setting_available(key) for key in (
        "R2_ENDPOINT_URL", "R2_BUCKET", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY"
    ))
    redis = _setting_available("REDIS_URL")
    capabilities = [
        {
            "name": "Script generation",
            "status": "Available" if _module_available("google.genai") else "Needs setup",
            "detail": "Gemini script service is in the codebase; runtime SDK availability is checked.",
        },
        {
            "name": "Character & style continuity",
            "status": "Available" if _module_available("services.character_voice") and _module_available("services.anime_style_director") else "Needs setup",
            "detail": "Character/style services exist; per-project reference approval remains a workflow step.",
        },
        {
            "name": "Image generation",
            "status": "Manual connector",
            "detail": "Google Flow uses the signed-in desktop connector or manual import; this is not a server-side Flow API.",
        },
        {
            "name": "Video generation",
            "status": "Available" if _module_available("services.video_provider_router") and ffmpeg else "Needs setup",
            "detail": "Local 2D provider and provider router are present; FFmpeg is required for MP4 output.",
        },
        {
            "name": "Voice & audio",
            "status": "Available" if _module_available("services.gemini_tts") else "Needs setup",
            "detail": "Narration and dialogue services are present; provider credentials may still be required.",
        },
        {
            "name": "Editing & subtitles",
            "status": "Available" if _module_available("services.video_renderer") and _module_available("services.subtitles") else "Needs setup",
            "detail": "Slideshow rendering and subtitle utilities are available in the app.",
        },
        {
            "name": "Export validation",
            "status": "Available" if ffmpeg and ffprobe else "Needs setup",
            "detail": "FFmpeg and ffprobe are both required for reliable render and final-file checks.",
        },
        {
            "name": "Durable project storage",
            "status": "Configured" if r2 else "Needs setup",
            "detail": "R2 credentials are detected without displaying their values.",
        },
        {
            "name": "Background job queue",
            "status": "Configured" if redis else "Needs setup",
            "detail": "Redis/RQ is optional; without REDIS_URL, queued work cannot run in the background.",
        },
    ]
    return {
        "capabilities": capabilities,
        "projects": scan_projects(project_root),
        "runtime": {
            "ffmpeg": ffmpeg,
            "ffprobe": ffprobe,
            "r2_configured": r2,
            "redis_configured": redis,
        },
    }
