"""Bridge the Studio's script-derived scenes into the deterministic asset planner."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from untraced_2d_engine.scene_asset_workflow import plan_scene_assets

_STOPWORDS = {
    "create", "cinematic", "illustrated", "frame", "video", "topic", "visual",
    "scene", "depict", "exact", "narration", "moment", "choose", "clearest",
    "action", "setting", "emotion", "represented", "passage", "preserve",
    "same", "direction", "continuity", "recurring", "characters", "faces",
    "clothing", "locations", "coherent", "detailed", "environment", "clean",
    "composition", "captions", "written", "text", "logos", "watermark",
    "this", "that", "with", "from", "into", "their", "they", "then",
    "have", "been", "will", "were", "when", "where", "what", "which",
    "about", "after", "before", "while", "under", "over", "through",
}


def _scene_tags(scene: dict[str, Any], topic: str) -> list[str]:
    source = " ".join((
        str(scene.get("narration_beat") or ""),
        str(scene.get("title") or ""),
        str(topic or ""),
    )).lower()
    tokens = re.findall(r"[a-z0-9]{3,}", source)
    tags: list[str] = []
    for token in tokens:
        if token not in _STOPWORDS and token not in tags:
            tags.append(token)
        if len(tags) >= 12:
            break
    return tags or ["background"]


def build_project_scene_asset_plan(
    project_folder: str | Path,
    *,
    include_user_drive_assets: bool = False,
    user_confirms_drive_asset_rights: bool = False,
) -> dict[str, Any]:
    """Plan per-scene background matches and persist the result in the project.

    Imported Drive assets are opt-in and remain marked USER_SUPPLIED_UNVERIFIED.
    The planner never treats still images as animation clips.
    """
    root = Path(project_folder).expanduser().resolve()
    manifest_path = root / "project.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Project manifest not found: {manifest_path}")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("Project manifest is unreadable.") from exc

    scenes = manifest.get("scenes")
    if not isinstance(scenes, list) or not scenes:
        raise ValueError("Build scene prompts from the narration script first.")

    planner_scenes = []
    for index, scene in enumerate(scenes, start=1):
        if not isinstance(scene, dict):
            raise ValueError(f"Project scene {index} is invalid.")
        description = str(scene.get("narration_beat") or scene.get("prompt") or "").strip()
        if not description:
            raise ValueError(f"Project scene {index} has no visual description.")
        planner_scenes.append({
            "description": description,
            "assets_needed": [{"role": "background", "tags": _scene_tags(scene, manifest.get("topic", ""))}],
        })

    assets_root = root / "assets"
    assets_root.mkdir(parents=True, exist_ok=True)
    result = plan_scene_assets(
        {
            "story_type": str(manifest.get("topic") or "story"),
            "visual_style": "consistent cinematic 2D anime",
            "aspect_ratio": str(manifest.get("aspect_ratio") or "9:16"),
            "scenes": planner_scenes,
        },
        assets_root,
        drive_assets_root=root,
        include_user_drive_assets=include_user_drive_assets,
        user_confirms_drive_asset_rights=user_confirms_drive_asset_rights,
    )
    plan_path = root / "scene_asset_plan.json"
    plan_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    manifest["scene_asset_plan_path"] = plan_path.name
    manifest["scene_asset_plan_summary"] = {
        "scene_count": result["scene_count"],
        "drive_asset_matches": sum(
            1 for scene in result["resolved_scenes"] for asset in scene["assets"]
            if asset.get("source") == "user_drive_library"
        ),
        "licensed_asset_matches": sum(
            1 for scene in result["resolved_scenes"] for asset in scene["assets"]
            if asset.get("source") == "licensed_bundle"
        ),
        "still_image_requests": len(result["flow_requests"]),
        "engine_motion_jobs": len(result["engine_motion_jobs"]),
        "render_ready": bool(result["render_ready"]),
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return result
