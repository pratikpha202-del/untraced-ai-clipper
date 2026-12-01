# UNTRACED Master Login & Connection Center

## What this adds

UNTRACED uses Streamlit's built-in OpenID Connect (OIDC) sign-in for one app-level Google login. The sidebar shows whether Gemini and R2 are configured and identifies integrations that still need their own authorization.

**Important:** this signs a person into the UNTRACED app. It is not a universal Google permission token. It does not automatically authorize Google Flow, YouTube publishing, or any other Google API.

## Configure Google sign-in

1. In Google Cloud Console, create or select a project and configure the OAuth consent screen.
2. Create an OAuth Client ID of type **Web application**.
3. Add the exact deployed app callback URL as an authorized redirect URI. Streamlit's default callback path is https://YOUR-APP-DOMAIN/oauth2callback.
4. In Streamlit Community Cloud, open the app's **Settings → Secrets** and add:

\`\`\`toml
[auth]
redirect_uri = "https://YOUR-APP-DOMAIN/oauth2callback"
cookie_secret = "REPLACE_WITH_A_LONG_RANDOM_SECRET"
client_id = "YOUR_GOOGLE_OAUTH_CLIENT_ID"
client_secret = "YOUR_GOOGLE_OAUTH_CLIENT_SECRET"
server_metadata_url = "https://accounts.google.com/.well-known/openid-configuration"
\`\`\`

Generate a unique random cookie secret and keep all secrets private. Never commit them to GitHub or paste them into chat.

5. Test sign-in while access gating is disabled. After confirming sign-in works, add:

\`\`\`toml
UNTRACED_REQUIRE_LOGIN = "true"
\`\`\`

The app then requires a signed-in Google account. Keep access to Streamlit app settings in case the identity provider needs repair.

## Service-specific permissions

- **Gemini:** configure GOOGLE_API_KEY separately. Google account sign-in does not supply this API key.
- **R2:** configure R2_ENDPOINT_URL, R2_BUCKET, R2_ACCESS_KEY_ID, and R2_SECRET_ACCESS_KEY. Keep local and hosted credentials in their respective secret stores.
- **Google Flow:** the current image connector relies on a Google Flow browser session and an unofficial local automation tool. The master OIDC login does not create or transfer that session. Do not upload browser cookies or profiles to the app.
- **YouTube:** publishing is not enabled by this login layer. A separate YouTube OAuth flow with the required scopes and refresh-token storage must be implemented before claiming a channel is connected.

## Security notes

- Do not store passwords, Google cookies, browser profiles, or raw OAuth tokens in project files.
- Do not share a single account password between services.
- Only enable login gating after the OIDC setup has been tested.
- Never enable paid cloud services or billing without explicit owner approval.
