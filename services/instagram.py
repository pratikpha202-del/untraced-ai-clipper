"""Instagram Reels publishing through Meta's official Content Publishing API.

Requires an Instagram Professional (Business or Creator) account, an Instagram
user ID, an access token with publishing permission, and a publicly reachable
MP4/MOV URL. The API fetches the video from that URL; local file paths and
private Google Drive links are not accepted.
"""
from __future__ import annotations

import os
import time
from typing import Callable


DEFAULT_GRAPH_VERSION = "v25.0"
DEFAULT_TIMEOUT = 20


def _setting(name: str, default: str | None = None) -> str | None:
    value = os.getenv(name)
    if value:
        return value
    try:
        import streamlit as st
        value = st.secrets.get(name)
        return str(value) if value else default
    except Exception:
        return default


def _credentials(ig_user_id: str | None, access_token: str | None) -> tuple[str, str, str]:
    user_id = (ig_user_id or _setting("INSTAGRAM_USER_ID") or "").strip()
    token = (access_token or _setting("INSTAGRAM_ACCESS_TOKEN") or "").strip()
    version = (_setting("INSTAGRAM_GRAPH_API_VERSION", DEFAULT_GRAPH_VERSION) or DEFAULT_GRAPH_VERSION).strip()
    if not user_id or not token:
        raise RuntimeError(
            "Instagram publishing is not configured. Add INSTAGRAM_USER_ID and "
            "INSTAGRAM_ACCESS_TOKEN in private Streamlit Secrets."
        )
    if not version.startswith("v") or not version[1:].replace(".", "").isdigit():
        raise ValueError("INSTAGRAM_GRAPH_API_VERSION must look like v25.0.")
    return user_id, token, version


def _request(method: str, url: str, token: str, *, data: dict | None = None,
             params: dict | None = None, timeout: int = DEFAULT_TIMEOUT,
             session=None) -> dict:
    try:
        if session is None:
            import requests
            session = requests
        response = session.request(
            method, url, data=data, params=params,
            headers={"Authorization": f"Bearer {token}"},
            timeout=timeout,
        )
    except Exception as exc:
        raise RuntimeError(f"Instagram API network request failed: {type(exc).__name__}: {exc}") from exc
    try:
        body = response.json()
    except Exception as exc:
        raise RuntimeError(f"Instagram API returned a non-JSON response (HTTP {response.status_code}).") from exc
    if not response.ok or body.get("error"):
        error = body.get("error") or {}
        message = error.get("message") or f"Instagram API HTTP {response.status_code}"
        code = error.get("code")
        suffix = f" (Meta error {code})" if code is not None else ""
        raise RuntimeError(f"Instagram publishing failed: {message}{suffix}")
    if not isinstance(body, dict):
        raise RuntimeError("Instagram API returned an unexpected response.")
    return body


def create_reel_container(video_url: str, caption: str, *, ig_user_id: str | None = None,
                          access_token: str | None = None, share_to_feed: bool = True,
                          session=None) -> str:
    """Create an Instagram Reel media container from a public video URL."""
    if not isinstance(video_url, str) or not video_url.startswith(("https://", "http://")):
        raise ValueError("Instagram needs a public HTTP(S) video URL; a local file path will not work.")
    if len(caption) > 2200:
        raise ValueError("Instagram Reel captions must be 2,200 characters or fewer.")
    user_id, token, version = _credentials(ig_user_id, access_token)
    body = _request(
        "POST", f"https://graph.facebook.com/{version}/{user_id}/media", token,
        data={
            "media_type": "REELS",
            "video_url": video_url,
            "caption": caption,
            "share_to_feed": "true" if share_to_feed else "false",
        },
        session=session,
    )
    container_id = str(body.get("id") or "").strip()
    if not container_id:
        raise RuntimeError("Instagram did not return a Reel container ID.")
    return container_id


def get_reel_container_status(container_id: str, *, access_token: str | None = None,
                              ig_user_id: str | None = None, session=None) -> dict:
    """Read Meta's processing status for a previously created Reel container."""
    _, token, version = _credentials(ig_user_id, access_token)
    if not str(container_id).strip():
        raise ValueError("container_id is required.")
    return _request(
        "GET", f"https://graph.facebook.com/{version}/{container_id}", token,
        params={"fields": "status_code,status"}, session=session,
    )


def publish_reel(video_url: str, caption: str, *, ig_user_id: str | None = None,
                 access_token: str | None = None, share_to_feed: bool = True,
                 max_wait_seconds: int = 300, poll_interval: int = 5,
                 sleep_fn: Callable[[float], None] = time.sleep,
                 session=None) -> dict:
    """Create, wait for processing, and publish one Reel.

    The function never publishes while the container is still processing and
    never retries the final publish call, avoiding accidental duplicate posts.
    """
    if max_wait_seconds < 0 or poll_interval < 1:
        raise ValueError("max_wait_seconds must be non-negative and poll_interval at least 1.")
    user_id, token, version = _credentials(ig_user_id, access_token)
    container_id = create_reel_container(
        video_url, caption, ig_user_id=user_id, access_token=token,
        share_to_feed=share_to_feed, session=session,
    )
    deadline = time.monotonic() + max_wait_seconds
    while True:
        status = get_reel_container_status(
            container_id, ig_user_id=user_id, access_token=token, session=session,
        )
        code = str(status.get("status_code") or "").upper()
        if code == "FINISHED":
            break
        if code in {"ERROR", "EXPIRED"}:
            detail = status.get("status") or code
            raise RuntimeError(f"Instagram Reel processing did not complete: {detail}")
        if code not in {"IN_PROGRESS", "PUBLISHED"}:
            raise RuntimeError(f"Instagram returned an unknown Reel status: {code or 'missing status_code'}.")
        if code == "PUBLISHED":
            media_id = str(status.get("id") or container_id)
            return {"container_id": container_id, "media_id": media_id, "status": "published"}
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(
                f"Instagram is still processing Reel container {container_id}. "
                "It has not been published; check its status before retrying."
            )
        sleep_fn(min(poll_interval, remaining))

    body = _request(
        "POST", f"https://graph.facebook.com/{version}/{user_id}/media_publish", token,
        data={"creation_id": container_id}, session=session,
    )
    media_id = str(body.get("id") or "").strip()
    if not media_id:
        raise RuntimeError(
            f"Instagram accepted the publish request but returned no media ID. "
            f"Check container {container_id} before retrying to avoid a duplicate."
        )
    return {"container_id": container_id, "media_id": media_id, "status": "published"}
