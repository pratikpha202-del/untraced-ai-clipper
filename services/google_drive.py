"""Per-user Google Drive storage using the narrow drive.file OAuth scope.

Drive refresh credentials are encrypted and persisted in the optional
server-side Supabase store. Without that backend, the connection remains
available for the active Streamlit session only.
"""
from __future__ import annotations

import base64
import hashlib
import json
import secrets
import time

from cryptography.fernet import Fernet, InvalidToken
from pathlib import Path
from urllib.parse import quote, urlencode

AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
API_ROOT = "https://www.googleapis.com/drive/v3"
UPLOAD_URL = "https://www.googleapis.com/upload/drive/v3/files"
DRIVE_SCOPE = "https://www.googleapis.com/auth/drive.file"
IDENTITY_SCOPES = "openid email"
USERINFO_URL = "https://oauth2.googleapis.com/tokeninfo"
FOLDER_MIME = "application/vnd.google-apps.folder"


def _requests():
    import requests
    return requests


def drive_oauth_config(secrets_obj) -> dict[str, str]:
    try:
        auth = secrets_obj.get("auth", {})
        block = secrets_obj.get("google_drive_oauth", {})
        return {
            "client_id": str(block.get("client_id") or auth.get("client_id") or "").strip(),
            "client_secret": str(block.get("client_secret") or auth.get("client_secret") or "").strip(),
            # Drive OAuth is handled by this app's root-page callback. Do not
            # inherit Streamlit's master OIDC callback (/oauth2callback), which
            # would intercept the Drive authorization code before this handler.
            "redirect_uri": str(
                block.get("redirect_uri")
                or "https://untraced-ai-clipper-ceyr6wzur8vijldxauysqe.streamlit.app/"
            ).strip(),
        }
    except Exception:
        return {"client_id": "", "client_secret": "", "redirect_uri": ""}


def oauth_configured(config: dict[str, str]) -> bool:
    return all(config.get(k) for k in ("client_id", "client_secret", "redirect_uri"))


def _streamlit_cookie_secret() -> str:
    """Read the existing private master-login cookie secret from Streamlit Secrets."""
    try:
        import streamlit as st
        auth = st.secrets.get("auth", {})
        return str(auth.get("cookie_secret") or "").strip()
    except Exception:
        return ""


def _oauth_state_key() -> bytes:
    """Return a stable server-side key without requiring the optional token store.

    The dedicated OAUTH_TOKEN_ENCRYPTION_KEY remains preferred. For session-only
    Drive use, derive a domain-separated Fernet key from Streamlit's existing
    private auth.cookie_secret. The secret itself is never returned to the client.
    """
    try:
        from services.drive_token_store import _setting
        value = _setting("OAUTH_TOKEN_ENCRYPTION_KEY")
    except Exception:
        value = ""
    if value:
        try:
            # Validate the configured key before using it.
            Fernet(value.encode("ascii"))
            return value.encode("ascii")
        except (UnicodeError, ValueError) as exc:
            raise RuntimeError("OAuth token encryption key is invalid.") from exc

    cookie_secret = _streamlit_cookie_secret()
    if not cookie_secret:
        raise RuntimeError(
            "Drive OAuth state needs OAUTH_TOKEN_ENCRYPTION_KEY or the existing auth.cookie_secret."
        )
    derived = hashlib.sha256(
        b"UNTRACED:google-drive-oauth-state:v1:" + cookie_secret.encode("utf-8")
    ).digest()
    return base64.urlsafe_b64encode(derived)


def _seal_oauth_state(verifier: str) -> str:
    payload = json.dumps({
        "verifier": verifier,
        "issued_at": int(time.time()),
        "nonce": secrets.token_urlsafe(24),
    }, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return Fernet(_oauth_state_key()).encrypt(payload).decode("ascii")


def _open_oauth_state(state: str) -> str | None:
    try:
        payload = Fernet(_oauth_state_key()).decrypt(state.encode("ascii"))
        data = json.loads(payload.decode("utf-8"))
        issued_at = int(data.get("issued_at", 0))
        age = time.time() - issued_at
        verifier = data.get("verifier")
        nonce = data.get("nonce")
        if age < -60 or age > 600 or not isinstance(verifier, str) or not verifier or not nonce:
            return None
        return verifier
    except (InvalidToken, ValueError, TypeError, KeyError, UnicodeError, RuntimeError):
        return None


def authorization_url(config: dict[str, str], session: dict) -> str:
    if not oauth_configured(config):
        raise RuntimeError("Google Drive OAuth client settings are not configured.")
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    # Streamlit may create a fresh session after Google's external redirect.
    # Keep the PKCE verifier inside authenticated ciphertext in OAuth state,
    # never in a browser-readable or session-only value.
    state = "drive_" + _seal_oauth_state(verifier)
    params = {
        "client_id": config["client_id"],
        "redirect_uri": config["redirect_uri"],
        "response_type": "code",
        "scope": IDENTITY_SCOPES + " " + DRIVE_SCOPE,
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "false",
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    return AUTHORIZE_URL + "?" + urlencode(params)


def handle_oauth_callback(session: dict, query_params, config: dict[str, str]) -> str | None:
    state = str(query_params.get("state") or "")
    if not state.startswith("drive_"):
        return None
    error = query_params.get("error")
    code = query_params.get("code")
    if error:
        return "Google Drive access was not approved. Other Studio features remain available."
    if not code:
        return "Google Drive callback failed: authorization code was missing (callback_missing_code)."
    if not oauth_configured(config):
        return "Google Drive OAuth settings are incomplete (oauth_config_missing)."
    # The encrypted state is self-contained, so callback verification survives
    # a new Streamlit session created by the Google redirect.
    verifier = _open_oauth_state(state[len("drive_"):])
    if not verifier:
        return "Google Drive callback failed: encrypted state was invalid or expired (state_invalid_or_expired)."
    stage = "token_exchange"
    try:
        response = _requests().post(TOKEN_URL, data={
            "code": str(code), "client_id": config["client_id"],
            "client_secret": config["client_secret"], "redirect_uri": config["redirect_uri"],
            "grant_type": "authorization_code", "code_verifier": verifier,
        }, timeout=25)
        response.raise_for_status()
        payload = response.json()
        granted = set(str(payload.get("scope", "")).split())
        if DRIVE_SCOPE not in granted or not payload.get("access_token") or not payload.get("id_token"):
            return "Google permission verification failed: Drive file scope or identity token is missing (permission_scope_missing)."
        stage = "identity_verification"
        identity_response = _requests().get(
            USERINFO_URL, params={"id_token": payload["id_token"]}, timeout=20
        )
        identity_response.raise_for_status()
        identity = identity_response.json()
        drive_email = str(identity.get("email", "")).strip().lower()
        try:
            import streamlit as st
            master_email = str(getattr(st.user, "email", "") or "").strip().lower()
        except Exception:
            master_email = ""
        if str(identity.get("email_verified", "")).lower() != "true" or not master_email or drive_email != master_email:
            return "Google account verification failed: use the same verified Gmail as your UNTRACED login (account_mismatch)."
        # Verify that the access token can actually call Drive before saving it.
        # drive.file permits listing app-created/opened files without broad Drive access.
        stage = "drive_api_verification"
        drive_check = _requests().get(
            API_ROOT + "/files",
            headers={"Authorization": "Bearer " + str(payload["access_token"])},
            params={"pageSize": 1, "fields": "files(id)"},
            timeout=20,
        )
        drive_check.raise_for_status()
        stage = "token_persistence"
        session["google_drive_token"] = {
            "access_token": payload["access_token"],
            "refresh_token": payload.get("refresh_token"),
            "expires_at": time.time() + int(payload.get("expires_in", 3600)),
            "scope": DRIVE_SCOPE,
            "account_email": drive_email,
        }
        session.pop("google_drive_folder_id", None)
        session.pop("google_drive_private_folder_id", None)
        persisted = False
        try:
            from services.drive_token_store import save_drive_token
            persisted = save_drive_token(session["google_drive_token"])
        except Exception:
            persisted = False
        session["google_drive_token_persistent"] = bool(persisted)
        if persisted:
            return "Google Drive connected and securely saved for future sessions."
        return "Google Drive connected for this session. Configure the optional Supabase token store to keep it connected after app restarts."
    except Exception as exc:
        # Expose only a safe stage and exception class; never log tokens, codes,
        # state values, email addresses, or provider response bodies.
        return f"Google Drive verification failed at {stage} ({type(exc).__name__})."


def restore_drive_token(session: dict, config: dict[str, str]) -> bool:
    """Restore the signed-in user's encrypted Drive token before rendering the app."""
    if connected(session):
        return True
    try:
        from services.drive_token_store import load_drive_token
        token = load_drive_token()
        if not token:
            return False
        session["google_drive_token"] = token
        # Refresh an expired access token now, so the connection check reflects
        # usable credentials rather than merely the presence of a saved record.
        _access_token(session, config)
        session["google_drive_token_persistent"] = True
        return connected(session)
    except Exception:
        session.pop("google_drive_token", None)
        session["google_drive_token_persistent"] = False
        return False


def connected(session: dict) -> bool:
    token = session.get("google_drive_token") or {}
    if not isinstance(token, dict):
        return False
    try:
        import streamlit as st
        master_email = str(getattr(st.user, "email", "") or "").strip().lower()
    except Exception:
        master_email = ""
    return bool(token.get("access_token") and master_email and
                token.get("account_email") == master_email)


def disconnect(session: dict) -> None:
    try:
        from services.drive_token_store import delete_drive_token
        delete_drive_token()
    except Exception:
        # A backend outage must not prevent clearing the local session.
        pass
    session.pop("google_drive_token_persistent", None)
    session.pop("google_drive_token", None)
    session.pop("google_drive_folder_id", None)
    session.pop("google_drive_private_folder_id", None)
    session.pop("google_drive_oauth_url", None)


def _access_token(session: dict, config: dict[str, str]) -> str:
    token = session.get("google_drive_token")
    if not isinstance(token, dict):
        raise RuntimeError("Connect Google Drive in Settings first.")
    if token.get("access_token") and float(token.get("expires_at", 0)) > time.time() + 60:
        return str(token["access_token"])
    refresh = token.get("refresh_token")
    if not refresh:
        raise RuntimeError("Google Drive session expired. Reconnect Drive in Settings.")
    response = _requests().post(TOKEN_URL, data={
        "client_id": config["client_id"], "client_secret": config["client_secret"],
        "refresh_token": refresh, "grant_type": "refresh_token",
    }, timeout=25)
    response.raise_for_status()
    updated = response.json()
    token["access_token"] = updated["access_token"]
    token["expires_at"] = time.time() + int(updated.get("expires_in", 3600))
    session["google_drive_token"] = token
    try:
        from services.drive_token_store import save_drive_token
        session["google_drive_token_persistent"] = bool(save_drive_token(token))
    except Exception:
        # Keep this session usable if the optional persistence backend is down.
        session["google_drive_token_persistent"] = False
    return str(token["access_token"])


def get_access_token(session: dict, config: dict[str, str]) -> str:
    """Return a current short-lived access token for the signed-in user's Drive session."""
    return _access_token(session, config)


def get_file_metadata(file_id: str, session: dict, config: dict[str, str]) -> dict:
    """Read metadata for a file/folder explicitly opened through Google Picker."""
    safe_id = str(file_id or "").strip()
    if not safe_id or "/" in safe_id:
        raise ValueError("A valid Google Drive file ID is required.")
    return _request(
        session, config, "GET", API_ROOT + "/files/" + quote(safe_id, safe=""),
        params={"fields": "id,name,mimeType,webViewLink,parents,trashed"},
    ).json()



def list_folder_files(folder_id: str, session: dict, config: dict[str, str],
                      *, page_token: str | None = None, page_size: int = 100) -> dict:
    """List non-trashed files in a folder explicitly selected through Google Picker.

    Returns one bounded page so large asset libraries do not overload Streamlit.
    """
    safe_id = str(folder_id or "").strip()
    if not safe_id or "/" in safe_id:
        raise ValueError("Select a valid Google Drive folder first.")
    size = max(1, min(int(page_size), 1000))
    params = {
        "q": "'" + safe_id.replace("\\", "\\\\").replace("'", "\\'") + "' in parents and trashed = false",
        "spaces": "drive",
        "pageSize": size,
        "orderBy": "folder,name",
        "fields": "nextPageToken,files(id,name,mimeType,size,modifiedTime,thumbnailLink,webViewLink,parents)",
        "includeItemsFromAllDrives": "true",
        "supportsAllDrives": "true",
    }
    if page_token:
        params["pageToken"] = str(page_token)
    data = _request(session, config, "GET", API_ROOT + "/files", params=params).json()
    return {
        "files": [item for item in data.get("files", []) if item.get("id") and not item.get("trashed")],
        "next_page_token": data.get("nextPageToken"),
    }



def verify_connection(session: dict, config: dict[str, str]) -> dict:
    """Make a live authenticated Drive API call and return the verified account."""
    data = _request(
        session, config, "GET", API_ROOT + "/about",
        params={"fields": "user(displayName,emailAddress),storageQuota"},
    ).json()
    user = data.get("user") or {}
    email = str(user.get("emailAddress") or "").strip().lower()
    token_email = str((session.get("google_drive_token") or {}).get("account_email") or "").strip().lower()
    if not email or not token_email or email != token_email:
        raise RuntimeError("Google Drive account identity did not match the authorized account.")
    try:
        import streamlit as st
        master_email = str(getattr(st.user, "email", "") or "").strip().lower()
    except Exception:
        master_email = ""
    if not master_email or email != master_email:
        raise RuntimeError("Google Drive account does not match the signed-in UNTRACED account.")
    return {
        "email": email,
        "display_name": str(user.get("displayName") or ""),
        "storage_quota": data.get("storageQuota") or {},
    }


def _request(session: dict, config: dict[str, str], method: str, url: str, **kwargs):
    headers = dict(kwargs.pop("headers", {}) or {})
    headers["Authorization"] = "Bearer " + _access_token(session, config)
    response = _requests().request(method, url, headers=headers, timeout=90, **kwargs)
    response.raise_for_status()
    return response


def _root_folder(session: dict, config: dict[str, str]) -> str:
    cached = session.get("google_drive_private_folder_id")
    if cached:
        return str(cached)
    query = "name = 'UNTRACED_PRIVATE_STORAGE' and mimeType = '" + FOLDER_MIME + "' and trashed = false"
    data = _request(session, config, "GET", API_ROOT + "/files", params={
        "q": query, "spaces": "drive", "fields": "files(id,name)", "pageSize": 10,
    }).json()
    folders = data.get("files", [])
    if folders:
        folder_id = folders[0]["id"]
    else:
        created = _request(session, config, "POST", API_ROOT + "/files", json={
            "name": "UNTRACED_PRIVATE_STORAGE", "mimeType": FOLDER_MIME,
        }, params={"fields": "id"}).json()
        folder_id = created["id"]
    session["google_drive_private_folder_id"] = folder_id
    return str(folder_id)


def _find_file(session: dict, config: dict[str, str], object_key: str) -> str | None:
    safe_key = object_key.replace("\\", "\\\\").replace("'", "\\'")
    query = "appProperties has { key='untraced_key' and value='" + safe_key + "' } and trashed = false"
    data = _request(session, config, "GET", API_ROOT + "/files", params={
        "q": query, "spaces": "drive", "fields": "files(id,name)", "pageSize": 10,
    }).json()
    files = data.get("files", [])
    return str(files[0]["id"]) if files else None


def ensure_folder(name: str, object_key: str, session: dict, config: dict[str, str],
                  parent_folder_id: str | None = None) -> str:
    """Find or create an app-owned Drive folder, optionally nested under a parent."""
    safe_key = object_key.replace("\\", "\\\\").replace("'", "\\'")
    query = "appProperties has { key='untraced_key' and value='" + safe_key + "' } and trashed = false"
    data = _request(session, config, "GET", API_ROOT + "/files", params={
        "q": query, "spaces": "drive", "fields": "files(id,name,mimeType)", "pageSize": 10,
    }).json()
    for item in data.get("files", []):
        if item.get("mimeType") == FOLDER_MIME:
            return str(item["id"])
    metadata = {
        "name": name, "mimeType": FOLDER_MIME,
        "appProperties": {"untraced_key": object_key},
    }
    metadata["parents"] = [str(parent_folder_id or _root_folder(session, config))]
    created = _request(session, config, "POST", API_ROOT + "/files", json=metadata,
                       params={"fields": "id,name,mimeType"}).json()
    if not created.get("id"):
        raise RuntimeError("Google Drive folder creation returned no file ID.")
    return str(created["id"])



def upload_file(local_path: str, object_key: str, session: dict, config: dict[str, str],
                parent_folder_id: str | None = None) -> str:
    path = Path(local_path)
    if not path.is_file() or path.stat().st_size == 0:
        raise RuntimeError("Cannot upload a missing or empty file to Google Drive.")
    existing_id = _find_file(session, config, object_key)
    metadata = {
        "name": path.name,
        "appProperties": {"untraced_key": object_key},
    }
    if not existing_id:
        metadata["parents"] = [str(parent_folder_id or _root_folder(session, config))]
    url = UPLOAD_URL + ("/" + existing_id if existing_id else "")
    headers = {
        "X-Upload-Content-Type": "application/octet-stream",
        "X-Upload-Content-Length": str(path.stat().st_size),
        "Content-Type": "application/json; charset=UTF-8",
    }
    start = _request(
        session, config, "PATCH" if existing_id else "POST", url,
        params={"uploadType": "resumable", "fields": "id,name"},
        headers=headers, json=metadata,
    )
    upload_url = start.headers.get("Location")
    if not upload_url or not upload_url.startswith("https://www.googleapis.com/upload/drive/v3/files"):
        raise RuntimeError("Google Drive did not return a valid resumable upload URL.")
    with path.open("rb") as source:
        result = _request(
            session, config, "PUT", upload_url,
            headers={
                "Content-Type": "application/octet-stream",
                "Content-Length": str(path.stat().st_size),
            },
            data=source,
        ).json()
    if not result.get("id"):
        raise RuntimeError("Google Drive upload completed without returning a file ID.")
    return str(result["id"])


def download_file(file_id: str, local_path: str, session: dict, config: dict[str, str]) -> str:
    import os
    os.makedirs(os.path.dirname(local_path) or ".", exist_ok=True)
    response = _request(session, config, "GET", API_ROOT + "/files/" + file_id,
                        params={"alt": "media"})
    with open(local_path, "wb") as destination:
        destination.write(response.content)
    return local_path



def delete_file(file_id: str, session: dict, config: dict[str, str]) -> bool:
    """Delete only a file carrying UNTRACED's appProperties ownership marker.

    This guard prevents project cleanup from deleting a user's original Drive files.
    Returns False when the ID is missing or the file is not owned by this app.
    """
    safe_id = str(file_id or "").strip()
    if not safe_id or "/" in safe_id:
        return False
    metadata = _request(
        session, config, "GET", API_ROOT + "/files/" + quote(safe_id, safe=""),
        params={"fields": "id,appProperties,trashed"},
    ).json()
    if metadata.get("trashed"):
        return True
    properties = metadata.get("appProperties") or {}
    if not properties.get("untraced_key"):
        return False
    _request(
        session, config, "DELETE", API_ROOT + "/files/" + quote(safe_id, safe=""),
    )
    return True


def delete_project_files(file_ids, session: dict, config: dict[str, str]) -> dict[str, list[str]]:
    """Idempotently clean a project's known UNTRACED-created Drive files.

    Unknown/unowned IDs are skipped; API failures are returned for retry rather
    than silently treated as successful deletion.
    """
    result = {"deleted": [], "skipped": [], "failed": []}
    seen = set()
    for raw_id in file_ids or []:
        file_id = str(raw_id or "").strip()
        if not file_id or file_id in seen:
            continue
        seen.add(file_id)
        try:
            if delete_file(file_id, session, config):
                result["deleted"].append(file_id)
            else:
                result["skipped"].append(file_id)
        except Exception:
            result["failed"].append(file_id)
    return result
