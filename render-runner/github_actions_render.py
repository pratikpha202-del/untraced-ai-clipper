"""GitHub Actions entry point for free, ephemeral UNTRACED rendering."""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path

from app import _send_video, _telegram_file
from services.video_renderer import render_slideshow


def main() -> dict:
    raw = os.environ.get("UNTRACED_RENDER_PAYLOAD", "")
    if not raw:
        raise SystemExit("UNTRACED_RENDER_PAYLOAD is required.")
    payload = json.loads(raw)
    project = payload.get("project") or {}
    chat_id = int(payload.get("chat_id") or 0)
    callback_ref = str(payload.get("callback_ref") or "")
    aspect = str(payload.get("aspect") or "16:9")
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    if not token or not chat_id or len(callback_ref) < 8:
        raise SystemExit("Telegram token, chat_id and callback_ref are required.")

    scenes = sorted(project.get("production", {}).get("scenes", []),
                    key=lambda item: int(item.get("scene", 0)))
    voice = project.get("voice") or {}
    if not scenes or not voice.get("file_id"):
        raise SystemExit("Project is missing generated scene images or narration.")
    missing = [str(item.get("scene")) for item in scenes if not item.get("image_file_id")]
    if missing:
        raise SystemExit("Missing Telegram image IDs for scenes: " + ", ".join(missing))
    if aspect not in {"16:9", "9:16"}:
        raise SystemExit("Aspect must be 16:9 or 9:16.")

    with tempfile.TemporaryDirectory(prefix="untraced-gha-") as directory:
        root = Path(directory)
        image_paths = []
        for index, scene in enumerate(scenes, 1):
            target = root / f"scene_{index:04d}.jpg"
            _telegram_file(token, scene["image_file_id"], target)
            image_paths.append(str(target))
            print(f"Downloaded scene {index}/{len(scenes)}", flush=True)
        audio = _telegram_file(token, voice["file_id"], root / "narration.wav")
        source = root / "source.mp4"
        final = root / "UNTRACED_final.mp4"
        render_slideshow(image_paths, str(audio), str(source), aspect=aspect)
        # Telegram Bot API cloud upload limit is 50 MB: create a mobile-friendly
        # 720p H.264/AAC delivery file before sending.
        width, height = (1280, 720) if aspect == "16:9" else (720, 1280)
        subprocess.run([
            "ffmpeg", "-hide_banner", "-y", "-i", str(source),
            "-vf", f"scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "27",
            "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(final)
        ], check=True, capture_output=True, text=True)
        size_mb = final.stat().st_size / (1024 * 1024)
        if size_mb > 49:
            raise RuntimeError(f"Final MP4 is {size_mb:.1f} MB; Telegram cloud upload limit is 50 MB.")
        result = _send_video(token, chat_id, final, project, callback_ref)
        video = result.get("video") or {}
        file_id = str(video.get("file_id") or "")
        if not file_id:
            raise RuntimeError("Telegram accepted the MP4 but did not return a video file ID.")
        delivery = {
            "telegram_video_file_id": file_id,
            "telegram_video_file_unique_id": str(video.get("file_unique_id") or ""),
            "telegram_message_id": result.get("message_id"),
            "size_mb": round(size_mb, 2),
            "scene_count": len(scenes),
        }
        print(json.dumps({
            "ok": True, "project_id": project.get("project_id"),
            "scene_count": len(scenes), "size_mb": round(size_mb, 2),
            "telegram_message_id": result.get("message_id")
        }), flush=True)
        return delivery


if __name__ == "__main__":
    main()
