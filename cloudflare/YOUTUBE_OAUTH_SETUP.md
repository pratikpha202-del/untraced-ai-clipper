# UNTRACED YouTube OAuth setup

This integration verifies a Telegram user's own YouTube subscriptions. It requests only the `youtube.readonly` scope and checks the exact UNTRACED channel ID. It does not collect Google passwords or store OAuth access tokens.

## 1. Enable the YouTube API

1. Open Google Cloud Console: https://console.cloud.google.com/
2. Select the project that will own the OAuth client.
3. Enable **YouTube Data API v3** in APIs & Services → Library.

## 2. Configure the OAuth consent screen

1. Open Google Auth Platform (or APIs & Services → OAuth consent screen).
2. Configure the app name, support email, developer contact email, and audience.
3. Add the scope `https://www.googleapis.com/auth/youtube.readonly`.
4. While testing in External / Testing mode, add the Google accounts that will test the bot as test users.
5. For unrestricted public use, complete Google's app verification / publishing requirements if Google requires them for this sensitive YouTube scope.

## 3. Create a Web OAuth client

Create Credentials → OAuth client ID → **Web application**.

Add this exact Authorized redirect URI:

```
https://untraced-telegram-control.pratikpha202.workers.dev/oauth/youtube/callback
```

Copy the Client ID and Client Secret. Never commit them to the repository or send them in Telegram/chat.

## 4. Find the UNTRACED channel ID

In YouTube Studio, open Settings → Channel → Advanced settings and copy the Channel ID (it starts with `UC` and is 24 characters). Confirm that the channel shown is the one behind `@Pratikuntraced`.

## 5. Add GitHub Actions repository secrets

In the repository, open Settings → Secrets and variables → Actions → New repository secret. Add:

- `GOOGLE_OAUTH_CLIENT_ID` — OAuth Web Client ID
- `GOOGLE_OAUTH_CLIENT_SECRET` — OAuth Web Client Secret
- `YOUTUBE_TARGET_CHANNEL_ID` — the exact `UC…` channel ID

The deployment workflow installs these as private Cloudflare Worker secrets and sets the fixed redirect URI automatically. Run the **Deploy UNTRACED Telegram Bot (Cloudflare Free)** workflow after adding the secrets (or merge this PR and let the main-branch deploy run).

## 6. Test

1. Open the Telegram bot and send `/start`.
2. Tap **Verify YouTube Subscription**.
3. Continue with the Google account that is subscribed to `@Pratikuntraced`.
4. Confirm that Telegram reports verified or not subscribed.
5. If Instagram is still pending, use **Request Admin Approval**; the single configured Admin remains the final fallback.

## Important limitations

- The OAuth check can verify YouTube only. Instagram's general API does not provide a supported way to confirm whether an arbitrary public user follows a professional account.
- A successful YouTube check alone does not grant bot access while Instagram remains pending. The existing explicit Admin approval flow remains in place.
- Google may show an unverified-app warning or restrict access until the OAuth consent screen is configured and any required verification is completed.
