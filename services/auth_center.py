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
    """Render a centered first-login screen; reveal the workspace only after sign-in."""
    import streamlit as st

    configured = _auth_configured()
    logged_in = _logged_in()
    # Login-first flow requested for the UNTRACED Studio workspace.
    require_login = _setting("UNTRACED_REQUIRE_LOGIN", "true").strip().lower() in {"1", "true", "yes"}

    if logged_in:
        with st.sidebar:
            email = getattr(st.user, "email", None) or "Google account"
            st.success(f"Signed in: {email}")
            if st.button("Sign out", key="untraced_sign_out"):
                st.logout()
            with st.expander("Connected services"):
                for item in integration_status():
                    st.markdown(f"**{item['service']}** — {item['status']}")
                    st.caption(item["detail"])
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
            st.markdown("</div>", unsafe_allow_html=True)
        return False

    if not configured:
        st.warning("Google login is not configured yet. Add the [auth] settings in Streamlit Secrets.")
        st.caption("Workspace access remains open until Google sign-in is configured.")
    return True
