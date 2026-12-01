"""Project planning and Google Flow asset hand-off helpers."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path


def slugify(value: str) -> str:
    value = re.sub(r"[^a-zA-Z0-9]+", "-", value.strip().lower()).strip("-")
    return value[:60] or "untitled-project"


def create_project(topic: str, root: str = "projects", scene_count: int = 12) -> dict:
    """Create a non-destructive project folder and a Flow image prompt manifest."""
    topic = topic.strip()
    if not topic:
        raise ValueError("Enter a topic before creating a project.")
    if not 1 <= scene_count <= 80:
        raise ValueError("scene_count must be between 1 and 80.")

    project_id = f"{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}-{slugify(topic)}"
    folder = Path(root) / project_id
    folder.mkdir(parents=True, exist_ok=False)
    for name in ("flow_images", "audio", "video", "scripts", "exports"):
        (folder / name).mkdir()

    scenes = []
    for number in range(1, scene_count + 1):
        scenes.append({
            "scene": number,
            "filename": f"scene_{number:03d}.png",
            "prompt": (
                f"Create a cinematic 2D illustrated scene for a YouTube documentary "
                f"about: {topic}. Scene {number} of {scene_count}. "
                "Maintain one consistent visual art direction, coherent character "
                "design, detailed environment, clean composition, no text, no logos. "
                "16:9 landscape image."
            ),
            "status": "waiting_for_google_flow_export",
        })

    manifest = {
        "project_id": project_id,
        "topic": topic,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "status": "assets_pending",
        "fixed_providers": {
            "images": "Google Flow (manual export/import hand-off)",
            "voice": "Google AI Studio / Gemini TTS API",
        },
        "scenes": scenes,
    }
    (folder / "project.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (folder / "FLOW_IMPORT_GUIDE.md").write_text(
        "# Google Flow image hand-off\n\n"
        "1. Open Google Flow and create/open a project.\n"
        "2. Generate each prompt from project.json as a 16:9 image.\n"
        "3. Export each image as PNG.\n"
        "4. Save files into flow_images using the exact scene filename "
        "(scene_001.png, scene_002.png, ...).\n"
        "5. Keep reference images/characters attached as Flow ingredients for "
        "visual continuity.\n\n"
        "This hand-off is intentional: this repository does not currently have "
        "a documented public Google Flow image-generation API integration.\n",
        encoding="utf-8",
    )
    return manifest | {"folder": str(folder)}
