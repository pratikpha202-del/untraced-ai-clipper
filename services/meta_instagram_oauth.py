"""Meta Login for Business OAuth for Instagram professional accounts and Facebook Pages."""
from __future__ import annotations

import secrets
import time
from urllib.parse import urlencode

import requests

from services.oauth_state import create_state, read_state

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
        raise RuntimeError("Meta Login for Business settings are incomplete.")
    state = create_state("meta")
    # Kept for UI compatibility only; callback validation is self-contained.
    session["meta_instagram_oauth_state"] = state
    params = {
        "client_id": config["app_id"], "redirect_uri": config["redirect_uri"],
        "config_id": config["config_id"], "response_type": "code", "state": state,
    }
    return f"https://www.facebook.com/{config.get('graph_version') or DEFAULT_GRAPH_VERSION}/dialog/oauth?" + urlencode(params)


def _error(response) -> str:
    try:
        body = response.json()
        err = body.get("error") or {}
        return str(err.get("message") or err.get("error_user_msg") or f"HTTP {response.status_code}")[:300]
    except Exception:
        return f"HTTP {getattr(response, 'status_code', 'error')}"


def handle_callback(session: dict, query_params, config: dict[str, str]) -> str | None:
    error, code, returned_state = query_params.get("error"), query_params.get("code"), query_params.get("state")
    if not error and not code and not returned_state:
        return None
    if not str(returned_state or "").startswith("meta_"):
        return None
    state_payload = read_state("meta", str(returned_state or ""))
    session.pop("meta_instagram_oauth_state", None)
    if state_payload is None:
        return "Meta connection could not be verified. Start Connect Meta again; the secure state may have expired."
    if error:
        detail = str(query_params.get("error_description") or query_params.get("error_reason") or error)
        return f"Meta login was not completed: {detail[:240]}. No post was published."
    if not code:
        return "Meta connection callback did not include an authorization code. Start Connect Meta again."
    if not configured(config):
        return "Meta settings are incomplete. Add the app settings in Streamlit Secrets."
    version = config.get("graph_version") or DEFAULT_GRAPH_VERSION
    try:
        token_response = requests.get(
            f"https://graph.facebook.com/{version}/oauth/access_token",
            params={"client_id": config["app_id"], "client_secret": config["app_secret"],
                    "redirect_uri": config["redirect_uri"], "code": str(code)},
            timeout=25,
        )
        if not token_response.ok:
            return f"Meta token exchange failed: {_error(token_response)}. Check the exact redirect URI."
        token_data = token_response.json()
        access_token = str(token_data.get("access_token") or "").strip()
        if not access_token:
            return "Meta did not return an access token."

        # Facebook Page assets and page-scoped tokens for Reels publishing.
        pages_response = requests.get(
            f"https://graph.facebook.com/{version}/me/accounts",
            params={"fields": "id,name,access_token,tasks", "limit": 100, "access_token": access_token},
            timeout=25,
        )
        if not pages_response.ok:
            return f"Meta login worked, but Facebook Page lookup failed: {_error(pages_response)}. Enable pages_show_list, pages_read_engagement and pages_manage_posts in the Login configuration."
        pages = pages_response.json().get("data") or []
        page_options = []
        for page in pages:
            page_id = str(page.get("id") or "").strip()
            page_token = str(page.get("access_token") or "").strip()
            if page_id and page_token:
                page_options.append({"id": page_id, "name": str(page.get("name") or "Facebook Page"),
                                     "access_token": page_token, "tasks": page.get("tasks") or []})
        session["facebook_page_options"] = page_options

        # Resolve Instagram from the Page actually returned by Meta. The
        # Page edge is authoritative for Page-linked professional accounts;
        # assigned_instagram_accounts is retained as a compatibility fallback.
        instagram_name = ""
        instagram_lookup_errors = []
        instagram_accounts = []
        for page in page_options:
            page_id = page["id"]
            page_token = page["access_token"]
            try:
                linked_response = requests.get(
                    f"https://graph.facebook.com/{version}/{page_id}",
                    params={
                        "fields": "instagram_business_account{id,username,account_type},connected_instagram_account{id,username,account_type}",
                        "access_token": page_token,
                    },
                    timeout=25,
                )
                if not linked_response.ok:
                    instagram_lookup_errors.append(_error(linked_response))
                    continue
                linked_data = linked_response.json()
                account = (linked_data.get("instagram_business_account")
                           or linked_data.get("connected_instagram_account"))
                if account and account.get("id"):
                    instagram_accounts.append((account, page_token, page))
            except (ValueError, TypeError, requests.RequestException):
                instagram_lookup_errors.append("Page-linked Instagram lookup request failed")

        if not instagram_accounts:
            try:
                ig_response = requests.get(
                    f"https://graph.facebook.com/{version}/me/assigned_instagram_accounts",
                    params={"fields": "id,username,account_type", "limit": 100, "access_token": access_token},
                    timeout=25,
                )
                if ig_response.ok:
                    accounts = ig_response.json().get("data") or []
                    if len(accounts) == 1 and accounts[0].get("id"):
                        instagram_accounts.append((accounts[0], access_token, page_options[0] if len(page_options) == 1 else {}))
                else:
                    instagram_lookup_errors.append(_error(ig_response))
            except (ValueError, TypeError, requests.RequestException):
                instagram_lookup_errors.append("Assigned Instagram lookup request failed")

        # Keep every discovered account available for explicit selection. Never
        # silently attach an arbitrary account when several Pages/accounts exist.
        unique_accounts = {str(item[0].get("id")): item for item in instagram_accounts}
        instagram_account_options = []
        for account, instagram_token, linked_page in unique_accounts.values():
            username = str(account.get("username") or "").strip()
            if not username:
                continue
            instagram_account_options.append({
                "access_token": instagram_token,
                "user_id": str(account["id"]),
                "username": username,
                "account_type": str(account.get("account_type") or "Professional"),
                "page_id": str(linked_page.get("id") or ""),
                "page_name": str(linked_page.get("name") or ""),
                "expires_at": time.time() + int(token_data.get("expires_in", 0))
                if token_data.get("expires_in") else None,
            })
        session["instagram_account_options"] = instagram_account_options
        if len(instagram_account_options) == 1:
            ig_token = instagram_account_options[0]
            from services.oauth_token_store import save_oauth_token
            save_oauth_token("instagram", ig_token)
            session["instagram_oauth_token"] = ig_token
            session.pop("instagram_account_options", None)
            instagram_name = " and Instagram @" + ig_token["username"]
        elif len(instagram_account_options) > 1:
            instagram_lookup_errors.append(
                f"{len(instagram_account_options)} Instagram professional accounts found; choose one in Settings"
            )

        if len(page_options) == 1:
            from services.oauth_token_store import save_oauth_token
            page = page_options[0]
            fb_token = {"access_token": page["access_token"], "page_id": page["id"],
                        "page_name": page["name"], "tasks": page["tasks"]}
            persisted = save_oauth_token("facebook", fb_token)
            session["facebook_oauth_token"] = fb_token
            session.pop("facebook_page_options", None)
            suffix = " Encrypted connection saved." if persisted else " Connected for this session; configure private R2 + OAUTH_TOKEN_ENCRYPTION_KEY for persistence."
            return f"Facebook Page connected: {page['name']}{instagram_name}.{suffix}"
        if len(page_options) > 1:
            return f"Meta login succeeded. {len(page_options)} Facebook Pages found; choose the Page in Settings to finish connecting{instagram_name}."
        return "Meta login succeeded, but no Facebook Pages were returned. Add the Page to this Login for Business configuration and grant pages_show_list, pages_read_engagement and pages_manage_posts."
    except requests.RequestException as exc:
        response = getattr(exc, "response", None)
        return f"Meta connection failed: {_error(response) if response is not None else 'network request failed'}. No post was published."
    except (ValueError, TypeError):
        return "Meta returned an invalid authorization response. Please reconnect."
