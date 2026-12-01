# UNTRACED Master Login & Service Permission Policy

## Core rule

UNTRACED has **one master Google sign-in** for the app. After sign-in, each integration is checked separately. The app must request only the minimum access needed, only when the user starts or enables the feature that needs it.

A permission prompt is not a blanket request for all Google services. The user must approve each separate provider consent screen. If approval is declined, that feature stays unavailable and the rest of the Studio should continue to work where possible. The app may ask again later when the user retries or enables that feature.

## Master Google sign-in

Streamlit's built-in OpenID Connect sign-in is used only to identify the user to UNTRACED. It is not a universal Google API token and must not be treated as permission to access Drive, Flow, YouTube, or other Google services.

The sign-in should use only the basic OIDC identity scopes: `openid`, `email`, and `profile`. Do not add broad Google API scopes to the master login.

## Service-by-service access

| Service | Access method | When to ask/use it | If unavailable |
|---|---|---|---|
| UNTRACED account | Basic Google OIDC sign-in | At app entry | Keep workspace gated until sign-in succeeds |
| Gemini | Separately configured Google AI API key | When a Gemini feature is used | Disable Gemini-powered actions; preserve other tools |
| Cloudflare R2 | Separately configured R2 credentials | When cloud upload, sync, or background jobs are used | Use supported local/manual workflows |
| Google Flow | User's own Flow browser session; no app-wide Google token | When Flow image generation is started | Offer manual image import |
| YouTube | Separate OAuth consent, using only required YouTube publishing scopes | Only when user chooses to connect or publish | Keep export/download available; disable publishing |

Drive, Gmail, Calendar, and other APIs are **not requested by default**. Add an integration only when a real feature requires it.

## Consent and fallback requirements

1. Explain which service is being connected and why, immediately before its provider consent screen.
2. Request the narrowest scopes that support the selected action. Do not request unrelated read/write scopes.
3. Never infer consent from master sign-in or from an API key being configured.
4. If the user declines, record the feature as not connected for the current workflow and do not block unrelated Studio features.
5. Offer a retry/reconnect action only when the user later needs that feature.
6. Never request or store a Google password, OTP, browser cookie, or browser profile.
7. Never enable paid billing or a paid external service without the owner's explicit approval.
8. Keep OAuth tokens in an appropriate secret/token store; never write them to source files, logs, or chat.

## Current implementation boundary

The app has master Google OIDC sign-in, a separate YouTube upload-only OAuth flow, and readiness reporting. Gemini and R2 use separately configured credentials. Google Flow uses a browser-session/manual asset workflow. YouTube publishing becomes available only after the owner configures its separate OAuth client and approves consent.

**Important:** do not display a connected/authorized status until the provider confirms consent. The YouTube flow is separate from master sign-in and is not considered connected until Google returns the upload scope.

## YouTube publishing OAuth setup

YouTube publishing uses a dedicated OAuth client and the single scope
`https://www.googleapis.com/auth/youtube.upload`. It does not reuse the
master sign-in token. Enable **YouTube Data API v3**, configure a Web application
OAuth client, and register the Streamlit app's root URL as an authorized redirect URI.
If the OAuth consent screen is in Testing mode, add the owner's Google account as a test user.

Add the values only in Streamlit Community Cloud → app Settings → Secrets:

```toml
[youtube_oauth]
client_id = "YOUR_YOUTUBE_OAUTH_CLIENT_ID"
client_secret = "YOUR_YOUTUBE_OAUTH_CLIENT_SECRET"
redirect_uri = "https://untraced-ai-clipper-ceyr6wzur8vijldxauysqe.streamlit.app/"
```

The app uses state validation and PKCE for the authorization-code flow. Access
and refresh tokens are held only in the active Streamlit session and are not
persisted to files, logs, or R2. A new session may require reconnecting. The
upload visibility defaults to **private**; the owner must deliberately choose
unlisted or public before publishing. Publishing is enabled only after Google
returns the requested upload scope.
