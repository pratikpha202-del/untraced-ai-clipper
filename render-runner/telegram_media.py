"""Bounded-retry Telegram media downloads used by the render runner."""
from __future__ import annotations

import time
from pathlib import Path

import requests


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
