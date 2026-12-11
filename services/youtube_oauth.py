"""Narrow-scope YouTube OAuth and resumable video publishing.

The master Streamlit OIDC login is never reused as a YouTube API credential.
OAuth tokens are encrypted in private per-user R2 storage when configured.
The active Streamlit session holds only the in-memory working copy.
"""
from __future__ import annotations

import base64
import hashlib
import secrets
from pathlib import Path
from urllib.parse import urlencode, urlparse


AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
YOUTUBE_UPLOAD_SCOPE = "https://www.googleapis.com/auth/youtube.upload"


def _requests_module():
    """Load the HTTP client only for network operations; pure OAuth helpers stay testable."""
    import requests
    return requests


DEFAULT_YOUTUBE_REDIRECT_URI = "https://untraced-ai-clipper-ceyr6wzur8vijldxauysqe.streamlit.app/"


def youtube_oauth_config(secrets_obj) -> dict[str, str]:
    """Reuse master Web OAuth client credentials while keeping YouTube consent separate."""
    try:
        block = secrets_obj.get("youtube_oauth", {})
        auth = secrets_obj.get("auth", {})
        return {
            "client_id": str(block.get("client_id") or auth.get("client_id") or "").strip(),
            "client_secret": str(block.get("client_secret") or auth.get("client_secret") or "").strip(),
            "redirect_uri": str(block.get("redirect_uri") or DEFAULT_YOUTUBE_REDIRECT_URI).strip(),
        }
    except Exception:
        return {"client_id": "", "client_secret": "", "redirect_uri": ""}


def oauth_configured(config: dict[str, str]) -> bool:
    return all(config.get(key) for key in ("client_id", "client_secret", "redirect_uri"))


def ensure_oauth_state(session: dict) -> str:
    """Create an encrypted, self-contained state carrying the PKCE verifier."""
    from services.oauth_state import create_state
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    state = create_state("youtube", {"verifier": verifier})
    # Retain compatibility for UI/debug state cleanup; callback does not rely on it.
    session["youtube_oauth_state"] = state
    session["youtube_pkce_verifier"] = verifier
    session["youtube_pkce_challenge"] = challenge
    return state


def authorization_url(config: dict[str, str], session: dict) -> str:
    if not oauth_configured(config):
        raise RuntimeError("YouTube OAuth client settings are not configured.")
    state = ensure_oauth_state(session)
    params = {
        "client_id": config["client_id"],
        "redirect_uri": config["redirect_uri"],
        "response_type": "code",
        "scope": YOUTUBE_UPLOAD_SCOPE,
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "false",
        "state": state,
        "code_challenge": session["youtube_pkce_challenge"],
        "code_challenge_method": "S256",
    }
    return AUTHORIZE_URL + "?" + urlencode(params)


def handle_oauth_callback(session: dict, query_params, config: dict[str, str]) -> str | None:
    """Validate encrypted state and exchange callback code, even after a fresh session."""
    error = query_params.get("error")
    code = query_params.get("code")
    returned_state = str(query_params.get("state") or "")
    if not error and not code and not returned_state:
        return None

    from services.oauth_state import read_state
    state_payload = read_state("youtube", returned_state)
    session.pop("youtube_oauth_state", None)
    session.pop("youtube_pkce_verifier", None)
    session.pop("youtube_pkce_challenge", None)

    if error:
        return "YouTube connection was not approved. Other Studio features remain available."
    verifier = (state_payload or {}).get("verifier")
    if not code or not verifier:
        return "YouTube connection could not be verified. Start Connect YouTube again; the secure state may have expired."
    if not oauth_configured(config):
        return "YouTube OAuth settings are incomplete. Publishing remains disabled."

    try:
        requests = _requests_module()
    except ImportError:
        return "The HTTP client is not installed. Publishing remains disabled until the app rebuilds."

    try:
        response = requests.post(
            TOKEN_URL,
            data={
                "code": str(code),
                "client_id": config["client_id"],
                "client_secret": config["client_secret"],
                "redirect_uri": config["redirect_uri"],
                "grant_type": "authorization_code",
                "code_verifier": verifier,
            },
            timeout=20,
        )
        response.raise_for_status()
        token = response.json()
        scopes = set(str(token.get("scope", "")).split())
        if YOUTUBE_UPLOAD_SCOPE not in scopes:
            return "Google did not grant the required YouTube upload permission. Publishing remains disabled."
        if not token.get("access_token"):
            return "Google did not return a usable YouTube access token."
        saved_token = {
            "access_token": token["access_token"],
            "refresh_token": token.get("refresh_token"),
            "expires_at": __import__("time").time() + int(token.get("expires_in", 3600)),
            "scope": YOUTUBE_UPLOAD_SCOPE,
        }
        from services.oauth_token_store import save_oauth_token
        persisted = save_oauth_token("youtube", saved_token)
        session["youtube_oauth_token"] = saved_token
        if persisted:
            return "YouTube connected. Encrypted account connection saved for future sessions."
        return "YouTube connected for this session. Connect Google Drive and configure OAUTH_TOKEN_ENCRYPTION_KEY to keep it connected after a new session."
    except requests.RequestException:
        return "YouTube connection failed while contacting Google. Please retry; no publishing occurred."
    except (ValueError, TypeError):
        return "Google returned an invalid YouTube authorization response. Please reconnect."


def _access_token(session: dict, config: dict[str, str]) -> str:
    token = session.get("youtube_oauth_token")
    if not isinstance(token, dict):
        from services.oauth_token_store import load_oauth_token_data
        token = load_oauth_token_data("youtube")
        if token:
            session["youtube_oauth_token"] = token
    if not isinstance(token, dict):
        raise RuntimeError("Connect YouTube before publishing.")
    access = token.get("access_token")
    if access and float(token.get("expires_at", 0)) > __import__("time").time() + 60:
        return str(access)

    refresh = token.get("refresh_token")
    if not refresh:
        raise RuntimeError("YouTube authorization expired. Reconnect YouTube to continue.")
    requests = _requests_module()
    response = requests.post(
        TOKEN_URL,
        data={
            "client_id": config["client_id"],
            "client_secret": config["client_secret"],
            "refresh_token": refresh,
            "grant_type": "refresh_token",
        },
        timeout=20,
    )
    response.raise_for_status()
    updated = response.json()
    token["access_token"] = updated["access_token"]
    token["expires_at"] = __import__("time").time() + int(updated.get("expires_in", 3600))
    session["youtube_oauth_token"] = token
    from services.oauth_token_store import save_oauth_token
    save_oauth_token("youtube", token)
    return str(token["access_token"])


def publish_video(
    video_path: str,
    title: str,
    description: str,
    privacy_status: str,
    session: dict,
    config: dict[str, str],
) -> dict:
    """Upload one MP4 using YouTube's resumable upload protocol."""
    path = Path(video_path)
    if not path.is_file() or path.stat().st_size <= 0:
        raise RuntimeError("The rendered video file is missing or empty.")
    if privacy_status not in {"private", "unlisted", "public"}:
        raise ValueError("Invalid YouTube privacy setting.")
    clean_title = title.strip()
    if not clean_title:
        raise ValueError("Enter a YouTube video title.")
    if len(clean_title) > 100:
        raise ValueError("YouTube titles must be 100 characters or fewer.")

    token = _access_token(session, config)
    metadata = {
        "snippet": {"title": clean_title, "description": description.strip()[:5000]},
        "status": {"privacyStatus": privacy_status},
    }
    requests = _requests_module()
    start = requests.post(
        UPLOAD_URL,
        params={"uploadType": "resumable", "part": "snippet,status"},
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json; charset=UTF-8",
            "X-Upload-Content-Type": "video/mp4",
            "X-Upload-Content-Length": str(path.stat().st_size),
        },
        json=metadata,
        timeout=30,
    )
    start.raise_for_status()
    upload_uri = start.headers.get("Location")
    if not upload_uri:
        raise RuntimeError("YouTube did not return a resumable upload URL.")
    parsed_upload_uri = urlparse(upload_uri)
    if (
        parsed_upload_uri.scheme != "https"
        or parsed_upload_uri.hostname != "www.googleapis.com"
        or not parsed_upload_uri.path.startswith("/upload/youtube/v3/videos")
    ):
        raise RuntimeError("YouTube returned an unexpected resumable upload destination.")
    with path.open("rb") as video_file:
        uploaded = requests.put(
            upload_uri,
            data=video_file,
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "video/mp4",
                "Content-Length": str(path.stat().st_size),
            },
            timeout=(30, 900),
            allow_redirects=False,
        )
    uploaded.raise_for_status()
    result = uploaded.json()
    if not result.get("id"):
        raise RuntimeError("YouTube upload finished without returning a video ID.")
    return {"video_id": result["id"], "privacy_status": privacy_status}
