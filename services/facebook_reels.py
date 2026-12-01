"""Facebook Page Reels publishing using Meta Graph API local-video upload."""
from __future__ import annotations

from pathlib import Path
from urllib.parse import urlparse

DEFAULT_GRAPH_VERSION = "v25.0"

def _json_response(response, label: str) -> dict:
    try:
        body = response.json()
    except Exception as exc:
        raise RuntimeError(f"Facebook {label} returned a non-JSON response (HTTP {response.status_code}).") from exc
    if not response.ok or body.get("error"):
        error = body.get("error") or {}
        message = str(error.get("message") or f"HTTP {response.status_code}")
        code = error.get("code")
        raise RuntimeError(f"Facebook {label} failed: {message}" + (f" (Meta error {code})" if code is not None else ""))
    if not isinstance(body, dict):
        raise RuntimeError(f"Facebook {label} returned an unexpected response.")
    return body

def publish_page_reel(video_path: str, title: str, description: str, *, page_id: str,
                      page_access_token: str, graph_version: str = DEFAULT_GRAPH_VERSION,
                      session=None) -> dict:
    """Upload and publish one Reel to a Facebook Page. Never retries a publish phase."""
    path = Path(video_path)
    if not path.is_file() or path.stat().st_size <= 0:
        raise RuntimeError("The Facebook Reel video file is missing or empty.")
    if not str(page_id).strip() or not str(page_access_token).strip():
        raise RuntimeError("Connect a Facebook Page with publishing permissions first.")
    if not graph_version.startswith("v"):
        raise ValueError("Invalid Meta Graph API version.")
    if session is None:
        import requests as session
    endpoint = f"https://graph.facebook.com/{graph_version}/{page_id}/video_reels"
    headers = {"Authorization": f"Bearer {page_access_token}"}

    started = _json_response(session.post(endpoint, params={"upload_phase": "start"},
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
    _json_response(uploaded, "Reel binary upload")

    finished = _json_response(session.post(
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
        raise RuntimeError(f"Facebook accepted the upload but did not confirm publishing. Video ID: {video_id}")
    return {"video_id": video_id, "post_id": str(finished.get("post_id") or ""), "status": "published"}
