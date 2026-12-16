"""Bounded-retry Telegram media downloads used by the render runner."""
from __future__ import annotations

import time
from pathlib import Path
import json

import requests

def send_drive_link(token: str, chat_id: int, drive_url: str, project: dict, ref: str, aspect: str = "16:9") -> dict:
    """Send a private Google Drive link with the same approval controls as sendVideo."""
    variant_code = {"9:16": "916", "16:9": "169", "4:5": "45"}.get(aspect)
    if not variant_code:
        raise ValueError(f"Unsupported preview aspect: {aspect}")
    if not drive_url.startswith("https://drive.google.com/"):
        raise ValueError("A valid private Google Drive view link is required.")
    revision = int((project.get("render") or {}).get("revision") or 1)
    keyboard = {"inline_keyboard": [[
        {"text": f"Approve {aspect}", "callback_data": f"variant_approve:{ref}:{variant_code}:{revision}"},
        {"text": "Reject", "callback_data": f"variant_reject:{ref}:{variant_code}:{revision}"},
    ]]}
    response = requests.post(
        f"{TELEGRAM_API}/bot{token}/sendMessage",
        data={
            "chat_id": str(chat_id),
            "text": (
                f"UNTRACED FULL-QUALITY VIDEO | {aspect}\\n"
                f"{project.get('topic', 'Your project')}\\n"
                "The full-resolution MP4 is saved in your private Google Drive. "
                "Open it while signed in to the Google account connected to UNTRACED:\\n"
                f"{drive_url}\\n"
                "Review the video, then approve or reject below."
            ),
            "reply_markup": json.dumps(keyboard),
            "disable_web_page_preview": "false",
        },
        timeout=(15, 60),
    )
    response.raise_for_status()
    body = response.json()
    if not body.get("ok"):
        raise RuntimeError(body.get("description", "Telegram Drive-link message failed."))
    return body["result"]

TELEGRAM_API = "https://api.telegram.org"


def telegram_file(token: str, file_id: str, destination: Path) -> Path:
    """Download Telegram media with bounded retries for transient network resets."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(3):
        try:
            response = requests.get(
                f"{TELEGRAM_API}/bot{token}/getFile",
                params={"file_id": file_id}, timeout=(10, 30),
            )
            response.raise_for_status()
            body = response.json()
            if not body.get("ok") or not body.get("result", {}).get("file_path"):
                raise RuntimeError("Telegram did not return a downloadable file path.")
            file_path = body["result"]["file_path"]
            download = requests.get(
                f"{TELEGRAM_API}/file/bot{token}/{file_path}",
                timeout=(20, 180), stream=True,
            )
            download.raise_for_status()
            with destination.open("wb") as output:
                for chunk in download.iter_content(1024 * 1024):
                    if chunk:
                        output.write(chunk)
            if not destination.is_file() or destination.stat().st_size == 0:
                raise RuntimeError("Telegram media download was empty.")
            return destination
        except requests.HTTPError as exc:
            status = exc.response.status_code if exc.response is not None else 0
            destination.unlink(missing_ok=True)
            if status and status < 500 and status != 429:
                raise
            if attempt == 2:
                raise
        except requests.RequestException:
            destination.unlink(missing_ok=True)
            if attempt == 2:
                raise
        time.sleep(1 + attempt)
    raise RuntimeError("Telegram media download failed after bounded retries.")
