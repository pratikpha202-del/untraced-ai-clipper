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


def publish_facebook_page_reel(video_path: str, title: str, description: str, *,
                              page_id: str, page_access_token: str,
                              graph_version: str = DEFAULT_GRAPH_VERSION,
                              session=None) -> dict:
    """Upload and publish a local video as a Facebook Page Reel."""
    from pathlib import Path
    from urllib.parse import urlparse
    path = Path(video_path)
    if not path.is_file() or path.stat().st_size <= 0:
        raise RuntimeError("The Facebook Reel video file is missing or empty.")
    if not str(page_id).strip() or not str(page_access_token).strip():
        raise RuntimeError("Connect a Facebook Page with publishing permissions first.")
    if not graph_version.startswith("v") or not graph_version[1:].replace(".", "").isdigit():
        raise ValueError("Invalid Meta Graph API version.")
    if session is None:
        import requests
        session = requests

    def checked(response, label):
        try:
            body = response.json()
        except Exception as exc:
            raise RuntimeError(f"Facebook {label} returned non-JSON (HTTP {response.status_code}).") from exc
        if not response.ok or body.get("error"):
            error = body.get("error") or {}
            message = str(error.get("message") or f"HTTP {response.status_code}")
            code = error.get("code")
            raise RuntimeError(f"Facebook {label} failed: {message}" + (f" (Meta error {code})" if code is not None else ""))
        if not isinstance(body, dict):
            raise RuntimeError(f"Facebook {label} returned an unexpected response.")
        return body

    endpoint = f"https://graph.facebook.com/{graph_version}/{page_id}/video_reels"
    headers = {"Authorization": f"Bearer {page_access_token}"}
    started = checked(session.post(endpoint, params={"upload_phase": "start"},
                                   headers=headers, timeout=30), "Reel upload start")
    video_id = str(started.get("video_id") or "").strip()
    upload_url = str(started.get("upload_url") or "").strip()
    if not video_id or not upload_url:
        raise RuntimeError("Facebook did not return a Reel video ID and upload URL.")
    parsed = urlparse(upload_url)
    if parsed.scheme != "https" or parsed.hostname != "rupload.facebook.com":
        raise RuntimeError("Facebook returned an unexpected Reel upload destination.")

    with path.open("rb") as video_file:
        uploaded = session.post(
            upload_url,
            headers={
                "Authorization": f"OAuth {page_access_token}",
                "offset": "0",
                "file_size": str(path.stat().st_size),
                "Content-Type": "application/octet-stream",
            },
            data=video_file,
            timeout=(30, 900),
        )
    checked(uploaded, "Reel binary upload")
    finished = checked(session.post(
        endpoint,
        params={
            "upload_phase": "finish",
            "video_id": video_id,
            "video_state": "PUBLISHED",
            "title": str(title or "UNTRACED")[:255],
            "description": str(description or "")[:5000],
        },
        headers=headers,
        timeout=60,
    ), "Reel publish")
    if finished.get("success") is not True:
        raise RuntimeError(f"Facebook did not confirm publishing. Check video {video_id} before retrying.")
    return {"video_id": video_id, "post_id": str(finished.get("post_id") or ""), "status": "published"}


def publish_all_platforms(long_video_path: str, short_paths: list[str], title: str, description: str,
                          privacy_status: str, session: dict, youtube_config: dict,
                          facebook_page: dict | None = None,
                          graph_version: str = DEFAULT_GRAPH_VERSION) -> list[dict]:
    """Publish the long video to YouTube and each shared clip to all connected destinations."""
    import uuid
    from pathlib import Path
    from services.storage import (
        create_presigned_download_url, delete_object, storage_configured, upload_file,
    )
    from services.youtube_oauth import publish_video

    results: list[dict] = []
    youtube_connected = bool(session.get("youtube_oauth_token"))
    instagram = session.get("instagram_oauth_token") or {}
    instagram_connected = bool(instagram.get("access_token") and instagram.get("user_id"))
    facebook_connected = bool(facebook_page and facebook_page.get("id") and facebook_page.get("access_token"))

    def attempt(platform: str, item: str, action):
        try:
            result = action()
            results.append({"platform": platform, "item": item, "status": "published", "result": result})
        except Exception as exc:
            results.append({"platform": platform, "item": item, "status": "failed",
                            "message": f"{type(exc).__name__}: {exc}"})

    if youtube_connected:
        long_description = (description.strip() + "\n\nLike, Subscribe and turn on notifications for more UNTRACED stories. #UNTRACED").strip()
        attempt("YouTube", "Long video", lambda: publish_video(
            long_video_path, title, long_description, privacy_status, session, youtube_config))
    else:
        results.append({"platform": "YouTube", "item": "Long video", "status": "skipped",
                        "message": "YouTube is not connected."})

    for index, short_path in enumerate(short_paths, start=1):
        path = Path(short_path)
        label = f"Vertical clip {index}"
        if not path.is_file() or path.stat().st_size <= 0:
            results.append({"platform": "All", "item": label, "status": "failed",
                            "message": "Clip file is missing or empty."})
            continue
        short_title = f"{title} | Short {index}"[:100]
        youtube_caption = (description.strip() + "\n\nLike and Subscribe for more. #UNTRACED #Shorts").strip()[:5000]
        instagram_caption = (description.strip() + "\n\nFollow, Like and Share. #UNTRACED #Reels").strip()[:2200]
        facebook_caption = (description.strip() + "\n\nFollow and Share for more. #UNTRACED").strip()[:5000]

        if youtube_connected:
            attempt("YouTube Shorts", label, lambda p=str(path), t=short_title, d=youtube_caption: publish_video(
                p, t, d, privacy_status, session, youtube_config))
        else:
            results.append({"platform": "YouTube Shorts", "item": label, "status": "skipped",
                            "message": "YouTube is not connected."})

        if instagram_connected:
            if not storage_configured():
                results.append({"platform": "Instagram", "item": label, "status": "failed",
                                "message": "Configure private R2 storage to create a temporary signed video URL for Meta."})
            else:
                object_key = f"publishing/tmp/{uuid.uuid4().hex}/{path.name}"
                published_successfully = False
                try:
                    upload_file(str(path), object_key, content_type="video/mp4")
                    video_url = create_presigned_download_url(object_key, expires_in=3600)
                    result = publish_reel(video_url, instagram_caption, ig_user_id=instagram["user_id"],
                                          access_token=instagram["access_token"], share_to_feed=True)
                    results.append({"platform": "Instagram", "item": label, "status": "published", "result": result})
                    published_successfully = True
                except Exception as exc:
                    results.append({"platform": "Instagram", "item": label, "status": "failed",
                                    "message": f"{type(exc).__name__}: {exc}"})
                finally:
                    # Keep the private object if Meta is still processing after a timeout;
                    # its signed URL expires after one hour and can then be safely cleaned up.
                    if published_successfully:
                        try:
                            delete_object(object_key)
                        except Exception:
                            pass
        else:
            results.append({"platform": "Instagram", "item": label, "status": "skipped",
                            "message": "Instagram is not connected."})

        if facebook_connected:
            attempt("Facebook Reels", label, lambda p=str(path), t=short_title, d=facebook_caption: publish_facebook_page_reel(
                p, t, d, page_id=facebook_page["id"], page_access_token=facebook_page["access_token"],
                graph_version=graph_version))
        else:
            results.append({"platform": "Facebook Reels", "item": label, "status": "skipped",
                            "message": "Connect a Facebook Page with pages_manage_posts permission."})
    return results
