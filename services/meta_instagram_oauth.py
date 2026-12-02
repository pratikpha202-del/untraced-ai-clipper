"""Meta OAuth for Instagram Professional accounts and Facebook Pages.

One Meta Login for Business callback can resolve both assigned Instagram assets
and Pages. Tokens are stored only in encrypted per-user R2 storage when enabled.
"""
from __future__ import annotations

import secrets
import time
from urllib.parse import urlencode

import requests

DEFAULT_REDIRECT_URI = "https://untraced-ai-clipper-ceyr6wzur8vijldxauysqe.streamlit.app/"
DEFAULT_GRAPH_VERSION = "v27.0"


def meta_instagram_config(secrets_obj) -> dict[str, str]:
    try:
        block = secrets_obj.get("meta_instagram", {})
        return {
            "app_id": str(block.get("app_id") or "").strip(),
            "app_secret": str(block.get("app_secret") or "").strip(),
            "config_id": str(block.get("config_id") or "").strip(),
            "redirect_uri": str(block.get("redirect_uri") or DEFAULT_REDIRECT_URI).strip(),
            "graph_version": str(block.get("graph_version") or DEFAULT_GRAPH_VERSION).strip(),
        }
    except Exception:
        return {"app_id": "", "app_secret": "", "config_id": "",
                "redirect_uri": DEFAULT_REDIRECT_URI, "graph_version": DEFAULT_GRAPH_VERSION}


def configured(config: dict[str, str]) -> bool:
    return all(config.get(key) for key in ("app_id", "app_secret", "config_id", "redirect_uri"))


def authorization_url(config: dict[str, str], session: dict) -> str:
    if not configured(config):
        raise RuntimeError("Meta Login settings are incomplete.")
    state = secrets.token_urlsafe(32)
    session["meta_instagram_oauth_state"] = state
    version = config.get("graph_version") or DEFAULT_GRAPH_VERSION
    params = {
        "client_id": config["app_id"],
        "redirect_uri": config["redirect_uri"],
        "config_id": config["config_id"],
        "response_type": "code",
        "state": state,
    }
    return f"https://www.facebook.com/{version}/dialog/oauth?" + urlencode(params)


def _meta_error_message(response) -> str:
    try:
        payload = response.json()
        error = payload.get("error") or {}
        message = str(error.get("message") or error.get("error_user_msg") or "").strip()
        if message:
            return message[:300]
    except (ValueError, TypeError, AttributeError):
        pass
    return f"HTTP {getattr(response, 'status_code', 'error')}"


def handle_callback(session: dict, query_params, config: dict[str, str]) -> str | None:
    error = query_params.get("error")
    code = query_params.get("code")
    returned_state = query_params.get("state")
    if not error and not code and not returned_state:
        return None

    expected_state = session.pop("meta_instagram_oauth_state", None)
    if not expected_state:
        return None
    if error:
        detail = str(query_params.get("error_description") or query_params.get("error_reason") or error)
        return f"Meta login was not completed: {detail[:240]}. No post was published."
    if not code or not secrets.compare_digest(str(returned_state or ""), str(expected_state)):
        return "Meta connection could not be verified. Start Connect Meta again."
    if not configured(config):
        return "Meta settings are incomplete. Instagram and Facebook publishing remain disabled."

    version = config.get("graph_version") or DEFAULT_GRAPH_VERSION
    try:
        response = requests.get(
            f"https://graph.facebook.com/{version}/oauth/access_token",
            params={
                "client_id": config["app_id"],
                "client_secret": config["app_secret"],
                "redirect_uri": config["redirect_uri"],
                "code": str(code),
            },
            timeout=20,
        )
        if not response.ok:
            return f"Meta token exchange failed: {_meta_error_message(response)}. Check the exact redirect URI and Login configuration."
        token_data = response.json()
        access_token = str(token_data.get("access_token") or "")
        if not access_token:
            return "Meta did not return an access token. Check the Login configuration."

        from services.oauth_token_store import save_oauth_token
        expires_at = time.time() + int(token_data.get("expires_in", 0)) if token_data.get("expires_in") else None
        connected = []

        # Resolve the Instagram professional account independently, so a missing
        # Page permission does not discard a valid Instagram connection.
        accounts_response = requests.get(
            f"https://graph.facebook.com/{version}/me/assigned_instagram_accounts",
            params={"fields": "id,username,account_type", "limit": 100,
                    "access_token": access_token},
            timeout=20,
        )
        if accounts_response.ok:
            accounts = accounts_response.json().get("data") or []
            if len(accounts) == 1:
                account = accounts[0]
                account_id = str(account.get("id") or "").strip()
                username = str(account.get("username") or "").strip()
                if account_id and username:
                    instagram_token = {
                        "access_token": access_token, "user_id": account_id,
                        "username": username,
                        "account_type": str(account.get("account_type") or "Professional"),
                        "expires_at": expires_at,
                    }
                    persisted = save_oauth_token("instagram", instagram_token)
                    session["instagram_oauth_token"] = instagram_token
                    connected.append(f"Instagram @{username}")
            elif len(accounts) > 1:
                connected.append("Instagram: multiple assets found; select one in Meta Login configuration")
        else:
            instagram_error = _meta_error_message(accounts_response)

        # Facebook Page publishing requires Page-list and content-management
        # permissions to be enabled in the Meta Login for Business configuration.
        pages_response = requests.get(
            f"https://graph.facebook.com/{version}/me/accounts",
            params={"fields": "id,name,access_token,tasks", "limit": 100,
                    "access_token": access_token},
            timeout=20,
        )
        if pages_response.ok:
            raw_pages = pages_response.json().get("data") or []
            pages = []
            for page in raw_pages:
                page_id = str(page.get("id") or "").strip()
                page_token = str(page.get("access_token") or "").strip()
                if page_id and page_token:
                    pages.append({
                        "id": page_id,
                        "name": str(page.get("name") or "Facebook Page"),
                        "access_token": page_token,
                        "tasks": page.get("tasks") or [],
                    })
            if pages:
                facebook_token = {"pages": pages, "user_token_expires_at": expires_at}
                persisted = save_oauth_token("facebook", facebook_token)
                session["facebook_oauth_token"] = facebook_token
                connected.append(f"{len(pages)} Facebook Page(s)")
            else:
                pages_error = "No Pages were returned for this account."
        else:
            pages_error = _meta_error_message(pages_response)

        if connected:
            storage_note = " Encrypted connections saved." if locals().get("persisted") else " Connections are active for this session; configure private R2 and OAUTH_TOKEN_ENCRYPTION_KEY for persistence."
            extra = ""
            if not pages_response.ok or not (pages_response.json().get("data") or []):
                extra = f" Facebook Page access is not ready ({locals().get('pages_error', 'no eligible Page')}); enable pages_show_list, pages_read_engagement and pages_manage_posts in the Meta Login configuration."
            return "Meta connected: " + " · ".join(connected) + "." + storage_note + extra
        detail = locals().get("pages_error") or locals().get("instagram_error") or "No eligible Instagram account or Facebook Page was assigned."
        return f"Meta login succeeded, but no publishable asset was connected: {detail}. Check assigned assets and permissions."
    except requests.RequestException:
        return "Meta connection failed because the network request could not be completed. No post was published."
    except (ValueError, TypeError):
        return "Meta returned an invalid authorization response. Please reconnect."
