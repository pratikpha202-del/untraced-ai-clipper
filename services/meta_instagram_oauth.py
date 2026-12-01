"""Meta Unified Login OAuth for Instagram professional accounts.

Uses Meta Login for Business configuration IDs. Tokens are encrypted in private
per-user R2 storage when configured; never log or store them in plaintext.
"""
from __future__ import annotations

import secrets
from urllib.parse import urlencode

import requests

DEFAULT_REDIRECT_URI = "https://untraced-ai-clipper-ceyr6wzur8vijldxauysqe.streamlit.app/"
DEFAULT_GRAPH_VERSION = "v25.0"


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
        raise RuntimeError("Meta Unified Login settings are incomplete.")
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
    """Return a short, non-secret Meta error detail suitable for the UI."""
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
    # This shared Streamlit root also receives Google OAuth callbacks.
    # Only claim a callback when this session started a Meta login.
    if not expected_state:
        return None
    if error:
        detail = str(query_params.get("error_description") or query_params.get("error_reason") or error)
        return f"Meta login was not completed: {detail[:240]}. No post was published."
    if not code or not secrets.compare_digest(
        str(returned_state or ""), str(expected_state)
    ):
        return "Instagram connection could not be verified. Start Connect Instagram again."
    if not configured(config):
        return "Meta settings are incomplete. Instagram publishing remains disabled."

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
        accounts_response = requests.get(
            f"https://graph.facebook.com/{version}/me/assigned_instagram_accounts",
            params={"fields": "id,username,account_type", "limit": 100,
                    "access_token": access_token},
            timeout=20,
        )
        if not accounts_response.ok:
            return f"Meta login returned a token, but Instagram asset lookup failed: {_meta_error_message(accounts_response)}. Check assigned Instagram assets and permissions."
        accounts = accounts_response.json().get("data") or []
        if not accounts:
            return (
                "Meta login succeeded, but no Instagram account was assigned to this app. "
                "Check that the configuration includes your Instagram asset and publishing permission."
            )
        if len(accounts) > 1:
            return (
                "Meta returned multiple Instagram accounts. This app currently requires one selected "
                "account; adjust the Meta Login configuration to include only the intended account."
            )
        account = accounts[0]
        account_id = str(account.get("id") or "").strip()
        username = str(account.get("username") or "").strip()
        if not account_id or not username:
            return "Meta returned an incomplete Instagram account record. No publishing was enabled."
        instagram_token = {
            "access_token": access_token,
            "user_id": account_id,
            "username": username,
            "account_type": str(account.get("account_type") or "Professional"),
            "expires_at": __import__("time").time() + int(token_data.get("expires_in", 0))
            if token_data.get("expires_in") else None,
        }
        from services.oauth_token_store import save_oauth_token
        persisted = save_oauth_token("instagram", instagram_token)
        session["instagram_oauth_token"] = instagram_token

        # Page publishing is optional: Instagram-only Meta Login configurations remain valid.
        page_notice = " Facebook Page publishing is not connected yet; enable pages_show_list, pages_read_engagement and pages_manage_posts in the Meta Login configuration, then reconnect."
        try:
            pages_response = requests.get(
                f"https://graph.facebook.com/{version}/me/accounts",
                params={"fields": "id,name,access_token,tasks", "limit": 100, "access_token": access_token},
                timeout=20,
            )
            if pages_response.ok:
                pages = []
                for page in (pages_response.json().get("data") or []):
                    page_id = str(page.get("id") or "").strip()
                    page_token = str(page.get("access_token") or "").strip()
                    if page_id and page_token:
                        pages.append({"id": page_id, "name": str(page.get("name") or "Facebook Page"), "access_token": page_token, "tasks": page.get("tasks") or []})
                if pages:
                    session["facebook_pages"] = pages
                    pages_persisted = save_oauth_token("facebook_pages", {"pages": pages})
                    page_notice = f" Facebook Page connected: {len(pages)} Page(s) available for Reels publishing."
                    persisted = persisted and pages_persisted
                else:
                    session["facebook_pages"] = []
                    from services.oauth_token_store import delete_oauth_token
                    delete_oauth_token("facebook_pages")
                    page_notice = " No Facebook Page with publishing access was returned. Check Page role and Meta permissions."
            else:
                session["facebook_pages"] = []
                from services.oauth_token_store import delete_oauth_token
                delete_oauth_token("facebook_pages")
                page_notice = " Facebook Page publishing still needs Meta Page permissions (pages_show_list, pages_read_engagement, pages_manage_posts)."
        except requests.RequestException:
            session["facebook_pages"] = []
            from services.oauth_token_store import delete_oauth_token
            delete_oauth_token("facebook_pages")
            page_notice = " Facebook Page lookup could not be completed; reconnect after checking Meta Page permissions."

        if persisted:
            return f"Instagram connected successfully: @{username}. Encrypted account connection saved.{page_notice}"
        return f"Instagram connected successfully: @{username} for this session. Add private R2 storage and OAUTH_TOKEN_ENCRYPTION_KEY to keep it connected after a new session.{page_notice}"
    except requests.RequestException as exc:
        response = getattr(exc, "response", None)
        detail = _meta_error_message(response) if response is not None else "network request failed"
        return f"Instagram connection failed: {detail}. No post was published."
    except (ValueError, TypeError):
        return "Meta returned an invalid Instagram authorization response. Please reconnect."
