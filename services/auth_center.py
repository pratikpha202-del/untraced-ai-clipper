"""UNTRACED master sign-in and integration readiness checks.

Google OIDC authenticates a person to this app. It does not implicitly grant
Google Flow, YouTube, or other Google API permissions.
"""
from __future__ import annotations

import os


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


def integration_status() -> list[dict[str, str]]:
    """Return honest readiness states; credentials alone do not prove OAuth consent."""
    try:
        from services.storage import storage_configured
        r2_ready = storage_configured()
    except Exception:
        r2_ready = False

    return [
        {"service": "Google account",
         "status": "Signed in" if _logged_in() else ("Login setup required" if _auth_configured() else "Not configured"),
         "detail": "Signs you into UNTRACED; it is not an API permission grant."},
        {"service": "Gemini API",
         "status": "Configured" if _setting("GOOGLE_API_KEY") else "Needs API key",
         "detail": "Used for script and voice generation where enabled."},
        {"service": "Cloud storage (R2)",
         "status": "Configured" if r2_ready else "Needs R2 credentials",
         "detail": "Stores temporary scene images and project assets."},
        {"service": "Google Flow",
         "status": "Browser session required",
         "detail": "No verified official OAuth/API connector is available in this project; master sign-in does not sign Flow in."},
        {"service": "YouTube publishing",
         "status": "Not integrated",
         "detail": "Requires a separate YouTube OAuth consent flow before publishing can be enabled."},
    ]


def render_account_center() -> bool:
    """Render sign-in and connection status. Return False only when access is gated."""
    import streamlit as st

    configured = _auth_configured()
    logged_in = _logged_in()
    require_login = _setting("UNTRACED_REQUIRE_LOGIN", "false").strip().lower() in {"1", "true", "yes"}

    with st.sidebar:
        st.markdown("## 🔐 UNTRACED Account")
        if configured and logged_in:
            email = getattr(st.user, "email", None) or "Google account"
            st.success(f"Signed in: {email}")
            if st.button("Sign out", key="untraced_sign_out"):
                st.logout()
        elif configured:
            st.info("Sign in once to access your UNTRACED workspace.")
            if st.button("Continue with Google", key="untraced_google_login", use_container_width=True):
                st.login()
        else:
            st.warning("Master login is not configured yet.")
            st.caption("Add the Google OIDC settings listed in docs/MASTER_LOGIN_SETUP.md.")

        with st.expander("Connected services", expanded=True):
            for item in integration_status():
                st.markdown(f"**{item['service']}** — {item['status']}")
                st.caption(item["detail"])

    if require_login and not configured:
        st.error("UNTRACED access is gated, but Google OIDC is not configured. Set up docs/MASTER_LOGIN_SETUP.md first.")
        return False
    if require_login and not logged_in:
        st.info("Sign in with Google from the sidebar to continue.")
        return False
    return True
