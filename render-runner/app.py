"""Self-hosted UNTRACED MP4 render service. No paid video SaaS or API is used."""
from __future__ import annotations

import hmac
import os
import tempfile
from pathlib import Path
from typing import Any

import requests
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from services.video_renderer import render_slideshow

TELEGRAM_API = "https://api.telegram.org"
app = FastAPI(title="UNTRACED Render Runner", version="1.0.0")


class RenderRequest(BaseModel):
    project: dict[str, Any]
    chat_id: int
    callback_ref: str = Field(min_length=8, max_length=32)
    aspect: str = "16:9"


def _authorized(value: str | None) -> bool:
    expected = os.getenv("RENDER_RUNNER_TOKEN", "")
    return bool(expected and value and hmac.compare_digest(value, expected))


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
    with destination.open("wb") as output:
        for chunk in download.iter_content(1024 * 1024):
            if chunk:
                output.write(chunk)
    if not destination.is_file() or destination.stat().st_size == 0:
        raise RuntimeError("Telegram media download was empty.")
    return destination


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
                "reply_markup": __import__("json").dumps(keyboard),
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
    return {"ok": True, "service": "UNTRACED Render Runner", "renderer": "FFmpeg"}


@app.post("/render")
def render(payload: RenderRequest, authorization: str | None = Header(default=None)):
    if not _authorized(authorization):
        raise HTTPException(status_code=401, detail="Unauthorized")
    token = os.getenv("TELEGRAM_BOT_TOKEN", "")
    if not token:
        raise HTTPException(status_code=503, detail="Telegram bot token is not configured.")
    project = payload.project
    scenes = sorted(project.get("production", {}).get("scenes", []), key=lambda x: int(x.get("scene", 0)))
    voice = project.get("voice", {})
    if not scenes or not voice.get("file_id"):
        raise HTTPException(status_code=422, detail="Project requires scene image file IDs and a saved narration voice file ID.")
    if payload.aspect not in {"16:9", "9:16", "4:5"}:
        raise HTTPException(status_code=422, detail="Aspect must be 16:9, 9:16 or 4:5.")
    missing = [str(item.get("scene")) for item in scenes if not item.get("image_file_id")]
    if missing:
        raise HTTPException(status_code=422, detail="Missing generated image IDs for scenes: " + ", ".join(missing))
    try:
        with tempfile.TemporaryDirectory(prefix="untraced-runner-") as tmp:
            root = Path(tmp)
            image_paths = []
            for index, scene in enumerate(scenes, 1):
                target = root / f"scene_{index:04d}.jpg"
                _telegram_file(token, scene["image_file_id"], target)
                image_paths.append(str(target))
            audio = _telegram_file(token, voice["file_id"], root / "narration.wav")
            output = root / "final.mp4"
            render_slideshow(image_paths, str(audio), str(output), aspect=payload.aspect)
            result = _send_video(token, payload.chat_id, output, project, payload.callback_ref)
            return {
                "ok": True,
                "project_id": project.get("project_id"),
                "scene_count": len(scenes),
                "video_file_id": result.get("video", {}).get("file_id"),
                "telegram_message_id": result.get("message_id"),
                "status": "awaiting_final_video_approval",
            }
    except requests.RequestException as exc:
        raise HTTPException(status_code=502, detail=f"Telegram media transfer failed: {exc}") from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Render failed: {exc}") from exc
