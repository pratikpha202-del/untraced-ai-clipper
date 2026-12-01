"""Public social-profile URL verification; publishing permissions remain OAuth-based."""
from __future__ import annotations

import os
import re
from urllib.parse import urlparse


def _secret(secrets_obj, key: str, env_key: str | None = None) -> str:
    value = os.getenv(env_key or key, "")
    if value:
        return value.strip()
    try:
        return str(secrets_obj.get(key, "") or "").strip()
    except Exception:
        return ""


def _https_url(value: str, allowed_hosts: set[str]) -> str:
    if not isinstance(value, str) or len(value) > 500:
        raise ValueError("Enter a valid profile URL.")
    parsed = urlparse(value.strip())
    if parsed.scheme not in {"https", "http"} or (parsed.hostname or "").lower() not in allowed_hosts:
        raise ValueError("Use the official profile URL from the supported platform.")
    if parsed.username or parsed.password:
        raise ValueError("Profile URLs must not contain login credentials.")
    return parsed.path.rstrip("/")


def verify_youtube_channel_url(url: str, secrets_obj) -> dict:
    """Resolve a YouTube handle/channel URL using the public YouTube Data API."""
    path = _https_url(url, {"youtube.com", "www.youtube.com", "m.youtube.com"})
    handle_match = re.fullmatch(r"/(@[A-Za-z0-9._-]{3,30})", path)
    channel_match = re.fullmatch(r"/channel/(UC[A-Za-z0-9_-]{20,})", path)
    if handle_match:
        params = {"part": "snippet", "forHandle": handle_match.group(1), "key": _secret(secrets_obj, "YOUTUBE_API_KEY", "YOUTUBE_API_KEY") or _secret(secrets_obj, "GOOGLE_API_KEY", "GOOGLE_API_KEY")}
    elif channel_match:
        params = {"part": "snippet", "id": channel_match.group(1), "key": _secret(secrets_obj, "YOUTUBE_API_KEY", "YOUTUBE_API_KEY") or _secret(secrets_obj, "GOOGLE_API_KEY", "GOOGLE_API_KEY")}
    else:
        raise ValueError("Use a YouTube handle URL (/@handle) or channel URL (/channel/UC...).")
    if not params["key"]:
        raise RuntimeError("Add YOUTUBE_API_KEY (or a Google API key with YouTube Data API v3 enabled) in private Streamlit Secrets.")
    import requests
    response = requests.get("https://www.googleapis.com/youtube/v3/channels", params=params, timeout=15)
    response.raise_for_status()
    items = response.json().get("items") or []
    if not items:
        raise RuntimeError("YouTube Data API could not find a public channel for that URL.")
    channel = items[0]
    channel_id = str(channel.get("id") or "")
    title = str((channel.get("snippet") or {}).get("title") or "YouTube channel")
    if not channel_id:
        raise RuntimeError("YouTube returned a channel record without a channel ID.")
    return {
        "verified": True,
        "channel_id": channel_id,
        "title": title,
        "canonical_url": f"https://www.youtube.com/channel/{channel_id}",
    }


def verify_instagram_profile_url(url: str, secrets_obj, *, user_id: str | None = None,
                                 access_token: str | None = None) -> dict:
    """Validate an Instagram profile URL and, when connected, match it to Meta's IG user."""
    path = _https_url(url, {"instagram.com", "www.instagram.com"})
    match = re.fullmatch(r"/([A-Za-z0-9._]{1,30})", path)
    if not match or match.group(1).lower() in {"p", "reel", "reels", "stories", "explore", "accounts"}:
        raise ValueError("Use a profile URL like https://instagram.com/yourhandle/")
    username = match.group(1).lstrip("@")
    user_id = str(user_id or _secret(secrets_obj, "INSTAGRAM_USER_ID")).strip()
    token = str(access_token or _secret(secrets_obj, "INSTAGRAM_ACCESS_TOKEN")).strip()
    if not user_id or not token:
        return {"verified": False, "username": username, "account_type": "unknown"}
    version = _secret(secrets_obj, "INSTAGRAM_GRAPH_API_VERSION") or "v25.0"
    if not re.fullmatch(r"v[0-9]+\.[0-9]+", version):
        raise ValueError("Instagram Graph API version setting is invalid.")
    import requests
    response = requests.get(
        f"https://graph.facebook.com/{version}/{user_id}",
        params={"fields": "id,username,account_type"},
        headers={"Authorization": f"Bearer {token}"},
        timeout=15,
    )
    response.raise_for_status()
    account = response.json()
    actual_username = str(account.get("username") or "")
    if actual_username.casefold() != username.casefold():
        raise RuntimeError(
            f"The Meta-connected account is @{actual_username or 'unknown'}, not @{username}. "
            "Check the Instagram account ID and token in private Secrets."
        )
    account_type = str(account.get("account_type") or "unknown")
    if account_type.upper() not in {"BUSINESS", "MEDIA_CREATOR", "CREATOR"}:
        raise RuntimeError("The connected Instagram account is not a supported Professional account.")
    return {
        "verified": True,
        "username": actual_username,
        "account_type": account_type,
        "user_id": str(account.get("id") or user_id),
    }
