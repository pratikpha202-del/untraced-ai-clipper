"""Encrypted, per-user persistence for social OAuth credentials.

Requires private R2 storage and OAUTH_TOKEN_ENCRYPTION_KEY. Tokens are never
written to source code, logs, or plaintext storage.
"""
from __future__ import annotations
import hashlib, json, os
from cryptography.fernet import Fernet

def _setting(name: str) -> str:
    value = os.getenv(name)
    if value: return str(value)
    try:
        import streamlit as st
        return str(st.secrets.get(name, "") or "")
    except Exception: return ""

def _email() -> str:
    try:
        import streamlit as st
        return str(getattr(st.user, "email", "") or "").strip().lower()
    except Exception: return ""

def _object_key(service: str, email: str) -> str:
    if service not in {"youtube", "instagram", "facebook_pages", "youtube_verification", "instagram_verification"}:
        raise ValueError("Unsupported OAuth service.")
    digest = hashlib.sha256(email.encode("utf-8")).hexdigest()
    area = "verification" if service.endswith("_verification") else "oauth"
    return f"users/{digest}/{area}/{service}.json"

def persistence_ready() -> bool:
    try:
        from services.storage import storage_configured
        key = _setting("OAUTH_TOKEN_ENCRYPTION_KEY")
        if not key or not storage_configured(): return False
        Fernet(key.encode("ascii"))
        return True
    except Exception: return False

def load_oauth_token_data(service: str, *, email: str | None = None) -> dict | None:
    address = (email or _email()).strip().lower()
    if not address or not persistence_ready(): return None
    from services.storage import get_json
    record = get_json(_object_key(service, address))
    if not record: return None
    if record.get("version") != 1 or not record.get("ciphertext"):
        raise ValueError("Stored OAuth token record has an unsupported format.")
    raw = Fernet(_setting("OAUTH_TOKEN_ENCRYPTION_KEY").encode("ascii")).decrypt(
        record["ciphertext"].encode("ascii")
    )
    value = json.loads(raw.decode("utf-8"))
    if not isinstance(value, dict): raise ValueError("Stored OAuth token is invalid.")
    return value

def save_oauth_token(service: str, token: dict, *, email: str | None = None) -> bool:
    """Encrypt and persist one service token; return False if durable storage is unavailable."""
    address = (email or _email()).strip().lower()
    if not address or not persistence_ready(): return False
    from services.storage import put_json
    previous = load_oauth_token_data(service, email=address) or {}
    merged = dict(previous)
    merged.update(token)
    if service == "youtube" and not merged.get("refresh_token") and previous:
        merged["refresh_token"] = previous.get("refresh_token")
    encrypted = Fernet(_setting("OAUTH_TOKEN_ENCRYPTION_KEY").encode("ascii")).encrypt(
        json.dumps(merged, separators=(",", ":")).encode("utf-8")
    ).decode("ascii")
    put_json(_object_key(service, address), {"version": 1, "ciphertext": encrypted})
    return True

def restore_oauth_tokens(session: dict) -> dict[str, bool]:
    restored = {}
    for service, session_key in (("youtube", "youtube_oauth_token"), ("instagram", "instagram_oauth_token"), ("facebook_pages", "facebook_pages")):
        if not session.get(session_key):
            try:
                token = load_oauth_token_data(service)
                if token:
                    session[session_key] = token
                    restored[service] = True
                else:
                    restored[service] = False
            except Exception:
                restored[service] = False
        else:
            restored[service] = True
        try:
            verification = load_verification(service)
            if verification:
                session[f"social_{service}_verified"] = verification.get("result")
                session[f"social_{service}_profile_url"] = verification.get("profile_url", "")
                session[f"social_{service}_profile_url_input"] = verification.get("profile_url", "")
        except Exception:
            pass
    return restored

def delete_oauth_token(service: str, *, email: str | None = None) -> bool:
    """Delete a user's encrypted token record when they explicitly disconnect."""
    address = (email or _email()).strip().lower()
    if not address:
        return False
    from services.storage import delete_object, storage_configured
    if not storage_configured():
        return False
    delete_object(_object_key(service, address))
    return True

def save_verification(service: str, payload: dict, *, email: str | None = None) -> bool:
    """Encrypt and persist a verified profile URL and its provider identity."""
    if service not in {"youtube", "instagram"}:
        raise ValueError("Unsupported verification service.")
    address = (email or _email()).strip().lower()
    if not address or not persistence_ready():
        return False
    from services.storage import put_json
    encrypted = Fernet(_setting("OAUTH_TOKEN_ENCRYPTION_KEY").encode("ascii")).encrypt(
        json.dumps(payload, separators=(",", ":")).encode("utf-8")
    ).decode("ascii")
    put_json(_object_key(service + "_verification", address), {"version": 1, "ciphertext": encrypted})
    return True

def load_verification(service: str, *, email: str | None = None) -> dict | None:
    if service not in {"youtube", "instagram"}:
        raise ValueError("Unsupported verification service.")
    address = (email or _email()).strip().lower()
    if not address or not persistence_ready():
        return None
    from services.storage import get_json
    record = get_json(_object_key(service + "_verification", address))
    if not record:
        return None
    if record.get("version") != 1 or not record.get("ciphertext"):
        raise ValueError("Stored verification record has an unsupported format.")
    raw = Fernet(_setting("OAUTH_TOKEN_ENCRYPTION_KEY").encode("ascii")).decrypt(
        record["ciphertext"].encode("ascii")
    )
    value = json.loads(raw.decode("utf-8"))
    if not isinstance(value, dict):
        raise ValueError("Stored verification record is invalid.")
    return value

def delete_verification(service: str, *, email: str | None = None) -> bool:
    if service not in {"youtube", "instagram"}:
        raise ValueError("Unsupported verification service.")
    address = (email or _email()).strip().lower()
    if not address:
        return False
    from services.storage import delete_object, storage_configured
    if not storage_configured():
        return False
    delete_object(_object_key(service + "_verification", address))
    return True
