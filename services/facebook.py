"""Publish vertical videos as Facebook Page Reels using Meta's official Graph API.

Uses the Page Reels upload flow: initialize, upload the local MP4 binary, then
finish/publish. A successful FINISH response means Meta accepted the request;
processing/public visibility may complete asynchronously.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

DEFAULT_GRAPH_VERSION = "v27.0"


def _setting(name: str, default: str | None = None) -> str | None:
    value = os.getenv(name)
    if value:
        return value
    try:
        import streamlit as st
        return str(st.secrets.get(name) or default) if st.secrets.get(name) else default
    except Exception:
        return default


def _credentials(page_id: str | None, access_token: str | None) -> tuple[str, str, str]:
    resolved_page = (page_id or _setting("FACEBOOK_PAGE_ID") or "").strip()
    token = (access_token or _setting("FACEBOOK_PAGE_ACCESS_TOKEN") or "").strip()
    version = (_setting("FACEBOOK_GRAPH_API_VERSION", DEFAULT_GRAPH_VERSION) or DEFAULT_GRAPH_VERSION).strip()
    if not resolved_page or not token:
        raise RuntimeError(
            "Facebook Reels publishing is not configured. Connect a Facebook Page "
            "and provide FACEBOOK_PAGE_ID plus FACEBOOK_PAGE_ACCESS_TOKEN in private Secrets."
        )
    if not version.startswith("v") or not version[1:].replace(".", "").isdigit():
        raise ValueError("FACEBOOK_GRAPH_API_VERSION must look like v27.0.")
    return resolved_page, token, version


def _json_response(response: Any, action: str) -> dict:
    try:
        body = response.json()
    except Exception as exc:
        raise RuntimeError(f"Facebook {action} returned non-JSON (HTTP {response.status_code}).") from exc
    if not isinstance(body, dict):
        raise RuntimeError(f"Facebook {action} returned an unexpected response.")
    if not response.ok or body.get("error"):
        error = body.get("error") or {}
        message = error.get("message") or f"HTTP {response.status_code}"
        code = error.get("code")
        suffix = f" (Meta error {code})" if code is not None else ""
        raise RuntimeError(f"Facebook Reels {action} failed: {message}{suffix}")
    return body


def _session(session=None):
    if session is not None:
        return session
    import requests
    return requests


def publish_reel(video_path: str, description: str, *, title: str = "",
                 page_id: str | None = None, access_token: str | None = None,
                 session=None, timeout: int = 180) -> dict:
    """Upload and submit one local video as a Facebook Page Reel.

    Does not automatically retry any POST: repeating a FINISH call could create
    duplicate publishing attempts. The result is 'submitted', not a guarantee
    that asynchronous processing has finished or the Reel is publicly visible.
    """
    path = Path(video_path).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Facebook Reel video not found: {path}")
    if path.stat().st_size <= 0:
        raise ValueError("Facebook Reel video is empty.")
    if not description.strip():
        raise ValueError("Facebook Reel description cannot be empty.")
    if len(description) > 5000:
        raise ValueError("Facebook Reel description is too long.")
    resolved_page, token, version = _credentials(page_id, access_token)
    client = _session(session)
    base = f"https://graph.facebook.com/{version}/{resolved_page}/video_reels"

    start_response = client.request(
        "POST", base, params={"upload_phase": "start"},
        headers={"Authorization": f"Bearer {token}"}, timeout=timeout,
    )
    started = _json_response(start_response, "upload initialization")
    video_id = str(started.get("video_id") or "").strip()
    if not video_id:
        raise RuntimeError("Facebook did not return a Reel video_id.")

    upload_url = str(started.get("upload_url") or "").strip()
    if not upload_url:
        upload_url = f"https://rupload.facebook.com/video-upload/{version}/{video_id}"
    if not upload_url.startswith("https://rupload.facebook.com/"):
        raise RuntimeError("Facebook returned an unexpected Reel upload URL.")

    with path.open("rb") as handle:
        upload_response = client.request(
            "POST", upload_url, data=handle,
            headers={
                "Authorization": f"OAuth {token}",
                "offset": "0",
                "file_size": str(path.stat().st_size),
                "Content-Type": "application/octet-stream",
            },
            timeout=timeout,
        )
    uploaded = _json_response(upload_response, "video upload")
    if uploaded.get("success") is False:
        raise RuntimeError("Facebook did not accept the Reel video upload.")

    finish_params = {
        "video_id": video_id,
        "upload_phase": "finish",
        "video_state": "PUBLISHED",
        "description": description,
    }
    if title.strip():
        finish_params["title"] = title.strip()
    finish_response = client.request(
        "POST", base, params=finish_params,
        headers={"Authorization": f"Bearer {token}"}, timeout=timeout,
    )
    finished = _json_response(finish_response, "publish submission")
    if finished.get("success") is False:
        raise RuntimeError("Facebook did not accept the Reel publish request.")
    return {
        "video_id": video_id,
        "status": "submitted",
        "message": "Facebook accepted the Reel publish request; processing may continue asynchronously.",
    }


def get_reel_status(video_id: str, *, page_id: str | None = None,
                    access_token: str | None = None, session=None,
                    timeout: int = 30) -> dict:
    """Fetch Meta's asynchronous upload/processing/publishing status."""
    if not str(video_id).strip():
        raise ValueError("video_id is required.")
    _, token, version = _credentials(page_id, access_token)
    response = _session(session).request(
        "GET", f"https://graph.facebook.com/{version}/{video_id}",
        params={"fields": "status"},
        headers={"Authorization": f"Bearer {token}"}, timeout=timeout,
    )
    return _json_response(response, "status lookup")
