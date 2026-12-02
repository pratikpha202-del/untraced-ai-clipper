"""Encrypted, per-user persistence for social OAuth credentials in private Google Drive.

Social credentials are Fernet-encrypted before they leave the app. The
encryption key remains in Streamlit Secrets; Drive stores ciphertext only.
A fresh Streamlit session must reconnect Drive first because Drive's own
refresh token is intentionally not stored in an unbootstrappable location.
"""
from __future__ import annotations

import hashlib
import json
import os

from cryptography.fernet import Fernet


def _setting(name: str) -> str:
    value = os.getenv(name)
    if value:
        return str(value)
    try:
        import streamlit as st
        return str(st.secrets.get(name, "") or "")
    except Exception:
        return ""


def _email() -> str:
    try:
        import streamlit as st
        return str(getattr(st.user, "email", "") or "").strip().lower()
    except Exception:
        return ""


def _object_key(service: str, email: str) -> str:
    if service not in {"youtube", "instagram", "facebook", "youtube_verification", "instagram_verification"}:
        raise ValueError("Unsupported OAuth service.")
    digest = hashlib.sha256(email.encode("utf-8")).hexdigest()
    area = "verification" if service.endswith("_verification") else "oauth"
    return f"users/{digest}/{area}/{service}.json"


def persistence_ready() -> bool:
    try:
        key = _setting("OAUTH_TOKEN_ENCRYPTION_KEY")
        if not key:
            return False
        Fernet(key.encode("ascii"))
        import streamlit as st
        from services.google_drive import connected
        return bool(_email() and connected(st.session_state))
    except Exception:
        return False


def _vault():
    from services import google_drive_vault
    return google_drive_vault


def load_oauth_token_data(service: str, *, email: str | None = None) -> dict | None:
    address = (email or _email()).strip().lower()
    if not address or not persistence_ready():
        return None
    record = _vault().get_json(_object_key(service, address))
    if not record:
        return None
    if record.get("version") != 1 or not record.get("ciphertext"):
        raise ValueError("Stored OAuth token record has an unsupported format.")
    raw = Fernet(_setting("OAUTH_TOKEN_ENCRYPTION_KEY").encode("ascii")).decrypt(
        record["ciphertext"].encode("ascii")
    )
    value = json.loads(raw.decode("utf-8"))
    if not isinstance(value, dict):
        raise ValueError("Stored OAuth token is invalid.")
    return value


def save_oauth_token(service: str, token: dict, *, email: str | None = None) -> bool:
    """Encrypt and persist one service token; return False when Drive is unavailable."""
    address = (email or _email()).strip().lower()
    if not address or not persistence_ready():
        return False
    previous = load_oauth_token_data(service, email=address) or {}
    merged = dict(previous)
    merged.update(token)
    if service == "youtube" and not merged.get("refresh_token") and previous:
        merged["refresh_token"] = previous.get("refresh_token")
    encrypted = Fernet(_setting("OAUTH_TOKEN_ENCRYPTION_KEY").encode("ascii")).encrypt(
        json.dumps(merged, separators=(",", ":")).encode("utf-8")
    ).decode("ascii")
    _vault().put_json(_object_key(service, address), {"version": 1, "ciphertext": encrypted})
    return True


def restore_oauth_tokens(session: dict) -> dict[str, bool]:
    restored = {}
    should_bootstrap_vault = persistence_ready() and not session.get("_oauth_drive_vault_bootstrapped")
    for service, session_key in (
        ("youtube", "youtube_oauth_token"),
        ("instagram", "instagram_oauth_token"),
        ("facebook", "facebook_oauth_token"),
    ):
        if session.get(session_key):
            restored[service] = True
            # Save tokens obtained before Drive was connected once, after the
            # user grants access to the private vault.
            if should_bootstrap_vault:
                try:
                    save_oauth_token(service, session[session_key])
                except Exception:
                    pass
        else:
            try:
                token = load_oauth_token_data(service)
                if token:
                    session[session_key] = token
                    restored[service] = True
                else:
                    restored[service] = False
            except Exception:
                restored[service] = False
        try:
            verification = load_verification(service)
            if verification:
                session[f"social_{service}_verified"] = verification.get("result")
                session[f"social_{service}_profile_url"] = verification.get("profile_url", "")
                session[f"social_{service}_profile_url_input"] = verification.get("profile_url", "")
        except Exception:
            pass
    if should_bootstrap_vault:
        session["_oauth_drive_vault_bootstrapped"] = True
    return restored


def delete_oauth_token(service: str, *, email: str | None = None) -> bool:
    """Delete a user's encrypted token record when they explicitly disconnect."""
    address = (email or _email()).strip().lower()
    if not address or not persistence_ready():
        return False
    return _vault().delete_object(_object_key(service, address))


def save_verification(service: str, payload: dict, *, email: str | None = None) -> bool:
    """Encrypt and persist a verified profile URL and its provider identity."""
    if service not in {"youtube", "instagram"}:
        raise ValueError("Unsupported verification service.")
    address = (email or _email()).strip().lower()
    if not address or not persistence_ready():
        return False
    encrypted = Fernet(_setting("OAUTH_TOKEN_ENCRYPTION_KEY").encode("ascii")).encrypt(
        json.dumps(payload, separators=(",", ":")).encode("utf-8")
    ).decode("ascii")
    _vault().put_json(_object_key(service + "_verification", address), {
        "version": 1, "ciphertext": encrypted
    })
    return True


def load_verification(service: str, *, email: str | None = None) -> dict | None:
    if service not in {"youtube", "instagram"}:
        raise ValueError("Unsupported verification service.")
    address = (email or _email()).strip().lower()
    if not address or not persistence_ready():
        return None
    record = _vault().get_json(_object_key(service + "_verification", address))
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
    if not address or not persistence_ready():
        return False
    return _vault().delete_object(_object_key(service + "_verification", address))
