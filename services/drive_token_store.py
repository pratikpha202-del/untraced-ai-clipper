"""Encrypted, per-account Google Drive OAuth persistence in Supabase.

The Supabase service-role key and Fernet key are server-side Streamlit Secrets.
Only ciphertext and a one-way account hash are stored in Postgres. The service
role key must never be exposed to browser code or committed to the repository.
"""
from __future__ import annotations

import hashlib
import json
import os
from urllib.parse import urlparse

from cryptography.fernet import Fernet, InvalidToken


TABLE = "untraced_oauth_tokens"
PROVIDER = "google_drive"


def _setting(name: str) -> str:
    value = os.getenv(name)
    if value:
        return str(value).strip()
    try:
        import streamlit as st
        return str(st.secrets.get(name, "") or "").strip()
    except Exception:
        return ""


def _account_email() -> str:
    try:
        import streamlit as st
        return str(getattr(st.user, "email", "") or "").strip().lower()
    except Exception:
        return ""


def _config() -> tuple[str, str]:
    url = _setting("SUPABASE_URL").rstrip("/")
    key = _setting("SUPABASE_SERVICE_ROLE_KEY")
    if not url or not key:
        return "", ""
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.netloc:
        return "", ""
    return url, key


def persistence_ready() -> bool:
    try:
        url, key = _config()
        encryption_key = _setting("OAUTH_TOKEN_ENCRYPTION_KEY")
        if not url or not key or not encryption_key:
            return False
        Fernet(encryption_key.encode("ascii"))
        return bool(_account_email())
    except Exception:
        return False


def _user_hash(email: str) -> str:
    address = str(email or "").strip().lower()
    if not address or "@" not in address:
        raise ValueError("A verified signed-in account is required.")
    return hashlib.sha256(address.encode("utf-8")).hexdigest()


def _headers(key: str, *, prefer: str | None = None) -> dict[str, str]:
    headers = {
        "apikey": key,
        "Authorization": "Bearer " + key,
        "Content-Type": "application/json",
    }
    if prefer:
        headers["Prefer"] = prefer
    return headers


def _request(method: str, *, email: str, params: dict | None = None,
             payload: dict | None = None):
    import requests

    url, key = _config()
    if not url or not key:
        raise RuntimeError("Supabase token storage is not configured.")
    response = requests.request(
        method,
        url + "/rest/v1/" + TABLE,
        headers=_headers(key, prefer="resolution=merge-duplicates,return=minimal" if method == "POST" else None),
        params=params,
        json=payload,
        timeout=20,
    )
    response.raise_for_status()
    return response


def _encrypted_record(token: dict) -> str:
    key = _setting("OAUTH_TOKEN_ENCRYPTION_KEY")
    if not key:
        raise RuntimeError("OAuth token encryption key is not configured.")
    return Fernet(key.encode("ascii")).encrypt(
        json.dumps(token, separators=(",", ":"), sort_keys=True).encode("utf-8")
    ).decode("ascii")


def _decrypt_record(ciphertext: str) -> dict:
    key = _setting("OAUTH_TOKEN_ENCRYPTION_KEY")
    if not key:
        raise RuntimeError("OAuth token encryption key is not configured.")
    try:
        value = json.loads(
            Fernet(key.encode("ascii")).decrypt(ciphertext.encode("ascii")).decode("utf-8")
        )
    except (InvalidToken, ValueError, UnicodeError) as exc:
        raise ValueError("Stored Google Drive credentials could not be decrypted.") from exc
    if not isinstance(value, dict):
        raise ValueError("Stored Google Drive credentials have an invalid format.")
    return value


def load_drive_token(*, email: str | None = None) -> dict | None:
    address = (email or _account_email()).strip().lower()
    if not address:
        return None
    response = _request(
        "GET",
        email=address,
        params={
            "select": "ciphertext",
            "user_hash": "eq." + _user_hash(address),
            "provider": "eq." + PROVIDER,
            "limit": "1",
        },
    )
    rows = response.json()
    if not rows:
        return None
    token = _decrypt_record(str(rows[0].get("ciphertext") or ""))
    if str(token.get("account_email") or "").strip().lower() != address:
        raise ValueError("Stored Google Drive account does not match the signed-in account.")
    if not token.get("refresh_token"):
        raise ValueError("Stored Google Drive credentials have no refresh token.")
    return token


def save_drive_token(token: dict, *, email: str | None = None) -> bool:
    address = (email or _account_email()).strip().lower()
    if not address or not isinstance(token, dict):
        return False
    if str(token.get("account_email") or "").strip().lower() != address:
        raise ValueError("Google Drive account does not match the signed-in account.")
    merged = dict(token)
    if not merged.get("refresh_token"):
        previous = load_drive_token(email=address)
        if previous:
            merged["refresh_token"] = previous.get("refresh_token")
    if not merged.get("refresh_token"):
        return False
    payload = {
        "user_hash": _user_hash(address),
        "provider": PROVIDER,
        "ciphertext": _encrypted_record(merged),
    }
    _request(
        "POST",
        email=address,
        params={"on_conflict": "user_hash,provider"},
        payload=payload,
    )
    # Do not report persistence success until the encrypted row can be read
    # back, decrypted with the active key, and matched to this account.
    verified = load_drive_token(email=address)
    return bool(
        verified
        and str(verified.get("account_email") or "").strip().lower() == address
        and verified.get("refresh_token") == merged.get("refresh_token")
    )


def delete_drive_token(*, email: str | None = None) -> bool:
    address = (email or _account_email()).strip().lower()
    if not address:
        return False
    response = _request(
        "DELETE",
        email=address,
        params={
            "user_hash": "eq." + _user_hash(address),
            "provider": "eq." + PROVIDER,
        },
    )
    return response.status_code in (200, 204)
