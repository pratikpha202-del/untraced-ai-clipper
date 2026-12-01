"""Project planning and Google Flow asset hand-off helpers."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path


def slugify(value: str) -> str:
    value = re.sub(r"[^a-zA-Z0-9]+", "-", value.strip().lower()).strip("-")
    return value[:60] or "untitled-project"


def create_project(topic: str, root: str = "projects", scene_count: int = 70) -> dict:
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
            "images": "Google Flow via local connector (download + R2 upload)",
            "voice": "Google AI Studio / Gemini TTS API",
        },
        "scenes": scenes,
    }
    (folder / "project.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (folder / "FLOW_IMPORT_GUIDE.md").write_text(
        "# UNTRACED Google Flow Connector\n\n"
        "1. Download project.json to a desktop with Google Chrome, Node.js 20+, "
        "and Python 3.11+.\n"
        "2. Install the local connector: npm install -g @swissmarley/gflow-cli\n"
        "3. Run gflow auth login, complete Google sign-in in the ordinary Chrome "
        "window, then run gflow doctor.\n"
        "4. Configure the existing R2 credentials as local environment variables "
        "(never upload Google cookies or browser profiles).\n"
        "5. From the UNTRACED repository root, run: "
        "python tools/flow_connector.py /path/to/project.json --max-scenes 1\n"
        "6. Verify the test image in R2, then run the command without --max-scenes "
        "to process all remaining scenes.\n"
        "7. Return to Studio and select Sync Flow images from cloud.\n\n"
        "This is an unofficial community connector, not a Google-supported API. "
        "It requires a desktop Chrome session and respects Flow's own quotas.\n",
        encoding="utf-8",
    )
    return manifest | {"folder": str(folder)}
