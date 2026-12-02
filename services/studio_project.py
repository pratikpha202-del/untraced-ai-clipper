"""Project planning and Google Flow asset hand-off helpers."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path


def slugify(value: str) -> str:
    value = re.sub(r"[^a-zA-Z0-9]+", "-", value.strip().lower()).strip("-")
    return value[:60] or "untitled-project"


def create_project(topic: str, root: str = "projects", scene_count: int | None = None) -> dict:
    """Create a non-destructive project folder and a Flow image prompt manifest."""
    topic = topic.strip()
    if not topic:
        raise ValueError("Enter a topic before creating a project.")
    if scene_count is not None and not 1 <= scene_count <= 80:
        raise ValueError("scene_count must be between 1 and 80.")

    project_id = f"{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}-{slugify(topic)}"
    folder = Path(root) / project_id
    folder.mkdir(parents=True, exist_ok=False)
    for name in ("flow_images", "audio", "video", "scripts", "exports"):
        (folder / name).mkdir()

    scenes = []
    if scene_count is not None:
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
        "status": "script_pending" if scene_count is None else "assets_pending",
        "scene_count": len(scenes),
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


def split_script_into_beats(script_text: str, target_words_per_scene: int = 22) -> list[str]:
    """Split narration into ordered visual beats while preserving its exact wording."""
    if target_words_per_scene < 1:
        raise ValueError("target_words_per_scene must be positive.")
    text = str(script_text or "").strip()
    if not text:
        raise ValueError("Enter or generate a narration script before creating scene prompts.")

    sentences = [part.strip() for part in re.split(r"(?<=[.!?।])\s+|\n+", text) if part.strip()]
    beats: list[str] = []
    current: list[str] = []
    current_count = 0

    def flush() -> None:
        nonlocal current, current_count
        if current:
            beats.append(" ".join(current))
            current = []
            current_count = 0

    for sentence in sentences:
        words = sentence.split()
        if len(words) > target_words_per_scene:
            flush()
            for start in range(0, len(words), target_words_per_scene):
                beats.append(" ".join(words[start:start + target_words_per_scene]))
            continue
        if current and current_count + len(words) > target_words_per_scene:
            flush()
        current.append(sentence)
        current_count += len(words)
    flush()
    return beats


def build_script_scene_plan(
    project_folder: str,
    topic: str,
    script_text: str,
    target_words_per_scene: int = 22,
) -> dict:
    """Create one Flow image prompt per script-derived visual beat."""
    folder = Path(project_folder)
    manifest_path = folder / "project.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Project manifest not found: {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    beats = split_script_into_beats(script_text, target_words_per_scene)
    total = len(beats)
    scenes = []
    for number, beat in enumerate(beats, start=1):
        scenes.append({
            "scene": number,
            "filename": f"scene_{number:03d}.png",
            "narration_beat": beat,
            "prompt": (
                f"Create one cinematic 2D illustrated 16:9 frame for the video topic: {topic}. "
                f"This is visual scene {number} of {total}. Depict this exact narration moment: "
                f"{beat}. Choose the clearest visual action, setting and emotion represented "
                "by this passage. Preserve the same art direction and continuity of recurring "
                "characters, faces, clothing and locations across the full story. One coherent "
                "moment, detailed environment, clean composition, no captions, no written text, "
                "no logos, no watermark."
            ),
            "status": "waiting_for_google_flow_export",
        })

    script_path = folder / "scripts" / "narration.txt"
    script_path.parent.mkdir(parents=True, exist_ok=True)
    script_path.write_text(str(script_text).strip(), encoding="utf-8")
    manifest.update({
        "topic": str(topic or manifest.get("topic", "")).strip(),
        "status": "assets_pending",
        "scene_count": total,
        "script_words": len(str(script_text).split()),
        "script_path": "scripts/narration.txt",
        "scenes": scenes,
    })
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest
