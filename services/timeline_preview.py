"""Build a deterministic, read-only multi-track timeline preview from a project manifest."""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any


class TimelinePlanError(ValueError):
    """Raised when a project cannot be represented on a timed timeline."""


def _duration(value: Any, scene_id: str) -> float:
    if isinstance(value, bool):
        raise TimelinePlanError(f"{scene_id} duration must be a positive number.")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise TimelinePlanError(f"{scene_id} is missing duration_seconds.") from exc
    if not math.isfinite(result) or result <= 0:
        raise TimelinePlanError(f"{scene_id} duration must be a finite positive number.")
    return result


def _asset_status(root: Path, value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        return "not_attached"
    candidate = (root / value).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        return "unsafe_path"
    if candidate.is_file():
        return "available"
    if Path(value).name == value:
        flow_candidate = (root / "flow_images" / value).resolve()
        try:
            flow_candidate.relative_to(root)
        except ValueError:
            return "unsafe_path"
        if flow_candidate.is_file():
            return "available"
    return "missing"


def build_timeline_preview(
    project: dict[str, Any],
    project_folder: str | Path,
) -> dict[str, Any]:
    """Create Visual, Narration, Subtitle and Music lanes without modifying assets."""
    if not isinstance(project, dict):
        raise TimelinePlanError("Project manifest must be an object.")
    scenes = project.get("scenes")
    if not isinstance(scenes, list) or not scenes:
        raise TimelinePlanError("Project has no scene plan to place on a timeline.")

    root = Path(project_folder).expanduser().resolve()
    tracks: dict[str, list[dict[str, Any]]] = {
        "visual": [], "narration": [], "subtitles": [], "music": [],
    }
    cursor = 0.0
    for index, scene in enumerate(scenes, start=1):
        if not isinstance(scene, dict):
            raise TimelinePlanError(f"Scene {index} is not a valid object.")
        scene_id = str(scene.get("id") or scene.get("scene") or f"scene_{index:03d}")
        duration = _duration(scene.get("duration_seconds"), scene_id)
        visual_asset = scene.get("video_path") or scene.get("image_path") or scene.get("filename")
        tracks["visual"].append({
            "clip": scene_id,
            "start_seconds": round(cursor, 3),
            "duration_seconds": duration,
            "source": str(visual_asset or ""),
            "asset_status": _asset_status(root, visual_asset),
        })

        narration_asset = scene.get("narration_audio") or scene.get("audio_path") or scene.get("voiceover_path")
        narration_text = scene.get("narration") or scene.get("narration_beat") or ""
        if narration_asset or narration_text:
            tracks["narration"].append({
                "clip": scene_id,
                "start_seconds": round(cursor, 3),
                "duration_seconds": duration,
                "source": str(narration_asset or "script cue"),
                "asset_status": _asset_status(root, narration_asset) if narration_asset else "text_only",
            })

        subtitle_text = scene.get("subtitle") or scene.get("caption") or narration_text
        if subtitle_text:
            tracks["subtitles"].append({
                "clip": scene_id,
                "start_seconds": round(cursor, 3),
                "duration_seconds": duration,
                "source": str(subtitle_text)[:160],
                "asset_status": "text_cue",
            })
        cursor += duration

    music_asset = project.get("music_path")
    if music_asset:
        tracks["music"].append({
            "clip": "project_music",
            "start_seconds": 0.0,
            "duration_seconds": round(cursor, 3),
            "source": str(music_asset),
            "asset_status": _asset_status(root, music_asset),
        })

    return {
        "project_id": str(project.get("project_id") or project.get("title") or "project"),
        "duration_seconds": round(cursor, 3),
        "scene_count": len(scenes),
        "tracks": [
            {"track_id": track_id, "label": label, "clips": tracks[track_id]}
            for track_id, label in (
                ("visual", "Visuals"),
                ("narration", "Narration"),
                ("subtitles", "Subtitles"),
                ("music", "Music"),
            )
        ],
        "clip_count": sum(len(clips) for clips in tracks.values()),
        "complete": True,
    }
