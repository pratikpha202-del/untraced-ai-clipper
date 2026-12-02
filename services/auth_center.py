"""UNTRACED master sign-in and integration readiness checks.

Google OIDC authenticates a person to this app. Service permissions are
separate and must be requested only when the user enables a feature that needs
them. Never treat the master sign-in as a universal Google API grant.
"""
from __future__ import annotations

import os
import hashlib


def _setting(name: str, default: str = "") -> str:
    value = os.getenv(name)
    if value:
        return value
    try:
        import streamlit as st
        value = st.secrets.get(name, default)
        return str(value) if value is not None else default
    except Exception:
        return default


def _auth_configured() -> bool:
    try:
        import streamlit as st
        auth = st.secrets.get("auth", {})
        required = ("client_id", "client_secret", "redirect_uri", "cookie_secret", "server_metadata_url")
        return all(auth.get(key) for key in required)
    except Exception:
        return False


def _logged_in() -> bool:
    try:
        import streamlit as st
        return bool(st.user.is_logged_in)
    except Exception:
        return False


def permission_policy() -> list[dict[str, str]]:
    """Describe the least-privilege access policy for each integration."""
    return [
        {
            "service": "UNTRACED account",
            "access": "Google sign-in only (openid, email, profile)",
            "when": "At login",
            "fallback": "Workspace remains gated until sign-in succeeds.",
        },
        {
            "service": "Gemini",
            "access": "Google AI API key; no extra Gmail scopes",
            "when": "When a Gemini feature is used",
            "fallback": "Disable Gemini-powered actions and keep other tools available.",
        },
        {
            "service": "Google Drive storage",
            "access": "Separate Google OAuth consent with the drive.file scope; access is limited to files created by UNTRACED",
            "when": "When the user connects Drive in Settings and saves project assets",
            "fallback": "Keep files in the active project and allow manual downloads.",
        },
        {
            "service": "Google Flow",
            "access": "User's own Google Flow browser session; no app-wide Google token",
            "when": "When Flow image generation is started",
            "fallback": "Allow manual image import if Flow access is unavailable.",
        },
        {
            "service": "YouTube",
            "access": "Separate YouTube OAuth consent with only the publishing scopes required",
            "when": "Only when the user chooses to connect/publish to YouTube",
            "fallback": "Keep video export/download available; do not enable publishing.",
        },
    ]



def _youtube_oauth_configured() -> bool:
    try:
        from services.youtube_oauth import oauth_configured, youtube_oauth_config
        import streamlit as st
        return oauth_configured(youtube_oauth_config(st.secrets))
    except Exception:
        return False


def _youtube_session_connected() -> bool:
    try:
        import streamlit as st
        return bool(st.session_state.get("youtube_oauth_token", {}).get("access_token"))
    except Exception:
        return False


def integration_status() -> list[dict[str, str]]:
    """Return honest readiness states; credentials alone do not prove OAuth consent."""
    try:
        from services.storage import storage_configured
        r2_ready = storage_configured()
    except Exception:
        r2_ready = False

    try:
        import streamlit as st
        from services.google_drive import connected as drive_connected
        drive_ready = drive_connected(st.session_state)
    except Exception:
        drive_ready = False

    return [
        {"service": "Google account",
         "status": "Signed in" if _logged_in() else ("Login setup required" if _auth_configured() else "Not configured"),
         "detail": "Master sign-in only. It does not grant access to Google Drive APIs."},
        {"service": "Gemini API",
         "status": "Configured" if _setting("GOOGLE_API_KEY") else "Needs API key",
         "detail": "Uses a separate API key; no additional Gmail permissions are requested."},
        {"service": "Google Drive storage",
         "status": "Connected for this session" if drive_ready else "Ready to connect",
         "detail": "Uses separate drive.file consent for files created by UNTRACED; does not read the user's whole Drive."},
        {"service": "Legacy background storage",
         "status": "Configured" if r2_ready else "Not configured (optional for Drive)",
         "detail": "R2 is used only by the old background worker and desktop Flow connector. Normal Google Drive project saving does not require R2."},
        {"service": "Google Flow",
         "status": "Browser session required",
         "detail": "Use the user's own Flow browser session when this feature is run; master sign-in does not sign Flow in."},
        {"service": "YouTube publishing",
         "status": "Connected for this session" if _youtube_session_connected() else ("Ready to connect" if _youtube_oauth_configured() else "Needs OAuth client setup"),
         "detail": "Separate OAuth uses only the YouTube upload scope; it does not reuse master Gmail sign-in."},
    ]




PERMISSION_KEYS = (
    "permission_youtube_publishing",
    "permission_gemini_ai",
    "permission_cloud_storage_r2",
    "permission_google_flow",
)


def _permission_object_key(email: str) -> str:
    digest = hashlib.sha256(email.strip().lower().encode("utf-8")).hexdigest()
    return f"users/{digest}/settings/permissions.json"


def _current_user_email() -> str:
    """Return the authenticated account email without storing it in permission metadata."""
    try:
        import streamlit as st
        return str(getattr(st.user, "email", "") or "").strip()
    except Exception:
        return ""


def _clear_account_permission_state(session) -> None:
    """Remove permission/onboarding state before loading a different signed-in account."""
    for key in PERMISSION_KEYS:
        session.pop(key, None)
    for key in (
        "permission_onboarding_complete",
        "permission_onboarding_version",
        "permission_step",
        "permission_flow_finished",
        "permission_store_error",
        "permission_storage_notice",
        "youtube_oauth_token",
        "instagram_oauth_token",
        "facebook_oauth_token",
        "facebook_page_options",
        "meta_user_access_token",
        "meta_instagram_oauth_url",
        "social_youtube_verified",
        "social_youtube_profile_url",
        "social_youtube_profile_url_input",
        "social_instagram_verified",
        "social_instagram_profile_url",
        "social_instagram_profile_url_input",
        "youtube_oauth_consent_url",
        "youtube_oauth_setup_needed",
        "google_drive_token",
        "google_drive_folder_id",
        "google_drive_oauth_url",
    ):
        session.pop(key, None)
    # Do not reopen the global onboarding dialog on every new browser session.
    # Provider consent is requested only when the user explicitly connects that service.
    session["show_permission_centre"] = False


def load_permission_choices(session) -> bool:
    """Load choices for the current signed-in account, never reusing another account's state."""
    email = _current_user_email()
    account_id = hashlib.sha256(email.strip().lower().encode("utf-8")).hexdigest() if email else ""

    # Streamlit can preserve session_state across logout/login. Bind the cache to the
    # authenticated email hash so a second Gmail account starts with a clean slate.
    if session.get("permission_account_id") != account_id:
        _clear_account_permission_state(session)
        session["permission_account_id"] = account_id
        session.pop("permission_choices_loaded", None)

    if session.get("permission_choices_loaded"):
        return bool(session.get("permission_choices_persistent", False))

    session["permission_choices_loaded"] = True
    if not email:
        session["permission_choices_persistent"] = False
        return False
    try:
        from services.storage import get_json, storage_configured
        if not storage_configured():
            session["permission_choices_persistent"] = False
            return False
        saved = get_json(_permission_object_key(email)) or {}
        if saved.get("onboarding_complete") is True and saved.get("onboarding_version", 0) >= 2:
            session["permission_onboarding_complete"] = True
            session["permission_onboarding_version"] = 2
            session["show_permission_centre"] = False
        for key in PERMISSION_KEYS:
            value = saved.get(key)
            if value in {"allowed", "denied", "pending"}:
                session[key] = value
        session["permission_choices_persistent"] = True
        return True
    except Exception as exc:
        session["permission_choices_persistent"] = False
        session["permission_store_error"] = f"{type(exc).__name__}: {exc}"
        return False


def save_permission_choice(session, state_key: str, choice: str) -> bool:
    """Save one permission choice to the configured legacy persistence backend."""
    if state_key not in PERMISSION_KEYS or choice not in {"allowed", "denied", "pending"}:
        raise ValueError("Invalid permission choice.")
    session[state_key] = choice
    email = ""
    try:
        import streamlit as st
        email = str(getattr(st.user, "email", "") or "").strip()
    except Exception:
        pass
    if not email:
        session["permission_choices_persistent"] = False
        return False
    try:
        from services.storage import get_json, put_json, storage_configured
        if not storage_configured():
            session["permission_choices_persistent"] = False
            return False
        key = _permission_object_key(email)
        saved = get_json(key) or {}
        saved[state_key] = choice
        put_json(key, saved)
        session["permission_choices_persistent"] = True
        session.pop("permission_store_error", None)
        return True
    except Exception as exc:
        session["permission_choices_persistent"] = False
        session["permission_store_error"] = f"{type(exc).__name__}: {exc}"
        return False


def complete_permission_onboarding(session) -> bool:
    """Persist that this user has completed the first permission review."""
    session["permission_onboarding_complete"] = True
    session["permission_onboarding_version"] = 2
    email = ""
    try:
        import streamlit as st
        email = str(getattr(st.user, "email", "") or "").strip()
    except Exception:
        pass
    if not email:
        session["permission_choices_persistent"] = False
        return False
    try:
        from services.storage import get_json, put_json, storage_configured
        if not storage_configured():
            session["permission_choices_persistent"] = False
            return False
        key = _permission_object_key(email)
        saved = get_json(key) or {}
        saved["onboarding_complete"] = True
        saved["onboarding_version"] = 2
        put_json(key, saved)
        session["permission_choices_persistent"] = True
        return True
    except Exception as exc:
        session["permission_choices_persistent"] = False
        session["permission_store_error"] = f"{type(exc).__name__}: {exc}"
        return False


def initialize_permission_onboarding(session) -> None:
    """Apply the sequential-permission migration once per signed-in session.

    Do not reset the active step on every Streamlit rerun: button clicks trigger
    reruns, and resetting here would send users back to permission 1 repeatedly.
    """
    if int(session.get("permission_onboarding_version", 0) or 0) < 2:
        session["permission_onboarding_complete"] = False
        session["permission_step"] = 0
        session["permission_onboarding_version"] = 2


def render_account_center() -> bool:
    """Render a centered first-login screen; reveal the workspace only after sign-in."""
    import streamlit as st

    configured = _auth_configured()
    logged_in = _logged_in()
    # Login-first flow requested for the UNTRACED Studio workspace.
    require_login = _setting("UNTRACED_REQUIRE_LOGIN", "true").strip().lower() in {"1", "true", "yes"}

    if logged_in:
        load_permission_choices(st.session_state)
        # Migrate once only. Streamlit reruns after every Allow/Deny click.
        initialize_permission_onboarding(st.session_state)
        # Service permissions are managed in Settings → Permissions.
        # Keep the legacy modal closed so Streamlit reruns cannot reopen it.
        st.session_state["show_permission_centre"] = False
        with st.sidebar:
            email = getattr(st.user, "email", None) or "Google account"
            st.success(f"Signed in: {email}")
            if st.button("Sign out", key="untraced_sign_out"):
                st.logout()
            with st.expander("Connected services"):
                for item in integration_status():
                    st.markdown(f"**{item['service']}** — {item['status']}")
                    st.caption(item["detail"])
            with st.expander("Permission policy"):
                st.caption("Only the permissions needed for a feature will be requested, at the moment that feature is used.")
                for item in permission_policy():
                    st.markdown(f"**{item['service']}**")
                    st.caption(f"Access: {item['access']}")
                    st.caption(f"When: {item['when']}")
                    st.caption(f"If unavailable: {item['fallback']}")
        return True

    if configured and require_login:
        st.markdown(
            "<style>.block-container {max-width: 900px; padding-top: 8vh;}</style>",
            unsafe_allow_html=True,
        )
        left, center, right = st.columns([1, 2, 1])
        with center:
            st.markdown("<div style='text-align:center'>", unsafe_allow_html=True)
            st.markdown("# 🔐 UNTRACED")
            st.subheader("Welcome to your AI Content Studio")
            st.write("Sign in with Google to open your workspace.")
            if st.button(
                "Continue with Google",
                key="untraced_google_login",
                use_container_width=True,
                type="primary",
            ):
                st.login()
            st.caption("Secure Google sign-in · Studio tabs appear after login.")
            st.caption("Only basic sign-in details are used here. Other service permissions are requested separately, only when needed.")
            st.markdown("</div>", unsafe_allow_html=True)
        return False

    if not configured:
        st.warning("Google login is not configured yet. Add the [auth] settings in Streamlit Secrets.")
        st.caption("Workspace access remains open until Google sign-in is configured.")
    return True
