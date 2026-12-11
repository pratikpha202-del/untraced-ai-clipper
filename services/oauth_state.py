"""Authenticated, short-lived OAuth state that survives Streamlit session resets."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import time

from cryptography.fernet import Fernet, InvalidToken


def _fernet() -> Fernet:
    key = str(os.getenv("OAUTH_TOKEN_ENCRYPTION_KEY") or "").strip()
    if not key:
        try:
            import streamlit as st
            key = str(st.secrets.get("OAUTH_TOKEN_ENCRYPTION_KEY") or "").strip()
            cookie_secret = str(st.secrets.get("auth", {}).get("cookie_secret") or "").strip()
        except Exception:
            cookie_secret = ""
        if not key and cookie_secret:
            digest = hashlib.sha256(
                b"UNTRACED:oauth-state:v1:" + cookie_secret.encode("utf-8")
            ).digest()
            key = base64.urlsafe_b64encode(digest).decode("ascii")
    if not key:
        raise RuntimeError(
            "OAuth callback protection needs OAUTH_TOKEN_ENCRYPTION_KEY or auth.cookie_secret."
        )
    try:
        return Fernet(key.encode("ascii"))
    except (UnicodeError, ValueError) as exc:
        raise RuntimeError("OAuth state encryption key is invalid.") from exc


def create_state(provider: str, payload: dict | None = None, *, ttl_seconds: int = 600) -> str:
    if provider not in {"youtube", "meta"}:
        raise ValueError("Unsupported OAuth state provider.")
    body = {
        "provider": provider,
        "issued_at": int(time.time()),
        "nonce": secrets.token_urlsafe(24),
        "payload": payload or {},
        "ttl": int(ttl_seconds),
    }
    encrypted = _fernet().encrypt(
        json.dumps(body, separators=(",", ":"), sort_keys=True).encode("utf-8")
    ).decode("ascii")
    return ("yt_" if provider == "youtube" else "meta_") + encrypted


def read_state(provider: str, state: str) -> dict | None:
    prefix = "yt_" if provider == "youtube" else "meta_" if provider == "meta" else ""
    if not prefix or not isinstance(state, str) or not state.startswith(prefix):
        return None
    try:
        body = json.loads(_fernet().decrypt(state[len(prefix):].encode("ascii")).decode("utf-8"))
        age = time.time() - int(body.get("issued_at", 0))
        ttl = max(1, min(int(body.get("ttl", 600)), 900))
        if (body.get("provider") != provider or age < -60 or age > ttl
                or not body.get("nonce") or not isinstance(body.get("payload"), dict)):
            return None
        return body["payload"]
    except (InvalidToken, ValueError, TypeError, KeyError, UnicodeError, RuntimeError):
        return None
