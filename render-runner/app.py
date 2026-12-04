"""Self-hosted UNTRACED MP4 render service. No paid video SaaS or API is used."""
from __future__ import annotations

import hmac
import json
import os
import subprocess
import tempfile
from pathlib import Path, PurePosixPath
from typing import Any

import requests
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from services.video_renderer import render_slideshow
from untraced_2d_engine.engine import encode_video, render_project

TELEGRAM_API = "https://api.telegram.org"
app = FastAPI(title="UNTRACED Render Runner", version="1.1.0")


class RenderRequest(BaseModel):
    project: dict[str, Any]
    chat_id: int
    callback_ref: str = Field(min_length=8, max_length=32)
    aspect: str = "16:9"
    # When present, render this authored 2D rig project instead of still images.
    animation_project: dict[str, Any] | None = None
    # Relative asset path -> Telegram file_id (transparent rig parts/backgrounds).
    animation_assets: dict[str, str] | None = None


def _authorized(value: str | None) -> bool:
    expected = os.getenv("RENDER_RUNNER_TOKEN", "")
    return bool(expected and value and hmac.compare_digest(value, expected))


def _safe_asset_destination(root: Path, relative: str) -> Path:
    if not isinstance(relative, str) or not relative or "\\" in relative:
        raise ValueError("Animation asset paths must be non-empty POSIX relative paths.")
    path = PurePosixPath(relative)
    if path.is_absolute() or any(part in ("", ".", "..") for part in path.parts):
        raise ValueError(f"Unsafe animation asset path: {relative}")
    if len(relative) > 240:
        raise ValueError("Animation asset path is too long.")
    destination = (root / Path(*path.parts)).resolve()
    if root.resolve() not in destination.parents:
        raise ValueError(f"Animation asset escapes the project folder: {relative}")
    return destination


def _telegram_file(token: str, file_id: str, destination: Path) -> Path:
    response = requests.get(
        f"{TELEGRAM_API}/bot{token}/getFile",
        params={"file_id": file_id}, timeout=30,
    )
    response.raise_for_status()
    body = response.json()
    if not body.get("ok") or not body.get("result", {}).get("file_path"):
        raise RuntimeError("Telegram did not return a downloadable file path.")
    file_path = body["result"]["file_path"]
    download = requests.get(
        f"{TELEGRAM_API}/file/bot{token}/{file_path}", timeout=(20, 180),
        stream=True,
    )
    download.raise_for_status()
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("wb") as output:
        for chunk in download.iter_content(1024 * 1024):
            if chunk:
                output.write(chunk)
    if not destination.is_file() or destination.stat().st_size == 0:
        raise RuntimeError("Telegram media download was empty.")
    return destination


def _render_owned_2d(
    token: str, animation_project: dict[str, Any], asset_file_ids: dict[str, str],
    narration_file_id: str, root: Path, aspect: str,
) -> Path:
    """Render real rigged frames, then mux the original narration; never downgrade to a slideshow."""
    if not isinstance(animation_project.get("scenes"), list) or not animation_project["scenes"]:
        raise ValueError("animation_project must contain authored 2D scenes.")
    if not isinstance(asset_file_ids, dict) or not asset_file_ids or len(asset_file_ids) > 250:
        raise ValueError("animation_assets must map 1–250 relative asset paths to Telegram file IDs.")
    for relative, file_id in asset_file_ids.items():
        if not isinstance(file_id, str) or not file_id.strip():
            raise ValueError(f"Missing Telegram file ID for animation asset: {relative}")
        _telegram_file(token, file_id, _safe_asset_destination(root, relative))

    narration = _telegram_file(token, narration_file_id, root / "narration.wav")
    project_path = root / "animation_project.json"
    project_path.write_text(json.dumps(animation_project, ensure_ascii=False), encoding="utf-8")
    frames = root / "animation_frames"
    result = render_project(project_path, frames, aspect=aspect)
    silent_video = root / "animation_silent.mp4"
    encode_video(frames, silent_video, fps=int(result["fps"]))
    final_video = root / "animation_final.mp4"
    subprocess.run([
        "ffmpeg", "-hide_banner", "-y", "-i", str(silent_video), "-i", str(narration),
        "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac",
        "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(final_video),
    ], check=True, capture_output=True, text=True)
    if not final_video.is_file() or final_video.stat().st_size == 0:
        raise RuntimeError("2D animation render did not produce a valid narrated MP4.")
    return final_video


def _send_video(token: str, chat_id: int, video: Path, project: dict, ref: str, aspect: str = "16:9") -> dict:
    url = f"{TELEGRAM_API}/bot{token}/sendVideo"
    variant_code = {"9:16": "916", "16:9": "169", "4:5": "45"}.get(aspect)
    if not variant_code:
        raise ValueError(f"Unsupported preview aspect: {aspect}")
    keyboard = {"inline_keyboard": [[
        {"text": f"Approve {aspect}", "callback_data": f"variant_approve:{ref}:{variant_code}"},
        {"text": "Reject", "callback_data": f"variant_reject:{ref}:{variant_code}"},
    ]]}
    with video.open("rb") as stream:
        response = requests.post(
            url,
            data={
                "chat_id": str(chat_id),
                "caption": f"UNTRACED VIDEO PREVIEW | {aspect}\n{project.get('topic', 'Your project')}\nApprove this format or reject it.",
                "supports_streaming": "true",
                "reply_markup": json.dumps(keyboard),
            },
            files={"video": (f"UNTRACED_{project.get('project_id', 'video')}.mp4", stream, "video/mp4")},
            timeout=(30, 900),
        )
    response.raise_for_status()
    body = response.json()
    if not body.get("ok"):
        raise RuntimeError(body.get("description", "Telegram video upload failed."))
    return body["result"]


@app.get("/health")
def health():
    return {"ok": True, "service": "UNTRACED Render Runner", "renderer": "owned-2d + FFmpeg"}


@app.post("/render")
def render(payload: RenderRequest, authorization: str | None = Header(default=None)):
    if not _authorized(authorization):
        raise HTTPException(status_code=401, detail="Unauthorized")
    token = os.getenv("TELEGRAM_BOT_TOKEN", "")
    if not token:
        raise HTTPException(status_code=503, detail="Telegram bot token is not configured.")
    project = payload.project
    voice = project.get("voice", {})
    if not voice.get("file_id"):
        raise HTTPException(status_code=422, detail="Project requires a saved narration voice file ID.")
    if payload.aspect not in {"16:9", "9:16", "4:5"}:
        raise HTTPException(status_code=422, detail="Aspect must be 16:9, 9:16 or 4:5.")
    animation_requested = payload.animation_project is not None or payload.animation_assets is not None
    scenes = sorted(project.get("production", {}).get("scenes", []), key=lambda x: int(x.get("scene", 0)))
    if not animation_requested:
        if not scenes:
            raise HTTPException(status_code=422, detail="Project requires scene image file IDs and narration, or an explicit animation_project.")
        missing = [str(item.get("scene")) for item in scenes if not item.get("image_file_id")]
        if missing:
            raise HTTPException(status_code=422, detail="Missing generated image IDs for scenes: " + ", ".join(missing))
    elif payload.animation_project is None or payload.animation_assets is None:
        raise HTTPException(status_code=422, detail="2D animation requires both animation_project and animation_assets; no slideshow fallback is allowed.")
    try:
        with tempfile.TemporaryDirectory(prefix="untraced-runner-") as tmp:
            root = Path(tmp)
            if animation_requested:
                output = _render_owned_2d(
                    token, payload.animation_project, payload.animation_assets,
                    voice["file_id"], root, payload.aspect,
                )
                render_mode = "owned_2d_animation"
                scene_count = len(payload.animation_project["scenes"])
            else:
                image_paths = []
                for index, scene in enumerate(scenes, 1):
                    target = root / f"scene_{index:04d}.jpg"
                    _telegram_file(token, scene["image_file_id"], target)
                    image_paths.append(str(target))
                audio = _telegram_file(token, voice["file_id"], root / "narration.wav")
                output = root / "final.mp4"
                render_slideshow(image_paths, str(audio), str(output), aspect=payload.aspect)
                render_mode = "legacy_slideshow"
                scene_count = len(scenes)
            result = _send_video(token, payload.chat_id, output, project, payload.callback_ref, payload.aspect)
            return {
                "ok": True,
                "project_id": project.get("project_id"),
                "scene_count": scene_count,
                "render_mode": render_mode,
                "video_file_id": result.get("video", {}).get("file_id"),
                "telegram_message_id": result.get("message_id"),
                "status": "awaiting_final_video_approval",
            }
    except requests.RequestException as exc:
        raise HTTPException(status_code=502, detail=f"Telegram media transfer failed: {exc}") from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Render failed: {exc}") from exc
