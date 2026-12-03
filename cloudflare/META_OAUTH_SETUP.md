# Meta OAuth for Telegram connections

The Telegram command `/connectall` now offers three separate authorization links:
YouTube upload, private Google Drive file access, and Facebook Page + linked
Instagram Professional access. Completing OAuth only stores credentials; it
does not publish any media.

## Meta Developer App configuration

1. Create or select a Meta app with Facebook Login / OAuth enabled.
2. Add the exact Worker callback URL to Valid OAuth Redirect URIs:
   `https://YOUR-CLOUDFLARE-WORKER-HOST/oauth/meta/callback`
3. Ensure the app has the Facebook Login product and the required Graph API
   permissions available for the app's mode/review status:
   - `pages_show_list`
   - `pages_read_engagement`
   - `pages_manage_posts`
   - `pages_manage_metadata` (Page management operations)
   - `instagram_basic`
   - `instagram_content_publish`
4. The Facebook Page must be accessible to the authorizing user and linked to
   an Instagram Professional account (Business or Creator).

## Cloudflare Worker settings

Set these Worker secrets/variables (never send their values in Telegram):

- `META_APP_ID` — Meta app ID.
- `META_APP_SECRET` — Meta app secret (secret).
- `META_OAUTH_REDIRECT_URI` — exact callback URL registered above.
- `META_GRAPH_API_VERSION` — optional; defaults to `v25.0`.

The Meta token is encrypted using the existing UNTRACED AES-GCM token
encryption helper before it is written to D1. The encrypted record contains the
user token and Page token; the table stores only non-secret Page/Instagram
labels alongside the ciphertext. Do not remove or rotate the existing
`YOUTUBE_PUBLISH_TOKEN_ENCRYPTION_KEY` without planning a token re-encryption.

## Connect from Telegram

1. Send `/connectall` in the private UNTRACED bot chat.
2. Complete the three authorization links, using the intended Google and Meta
   accounts.
3. Send `/connections` to verify YouTube, private Drive, Facebook Page and
   Instagram connection status.

If Meta returns more than one eligible Page, the current Telegram flow fails
closed rather than silently choosing a Page. Use the existing web settings
Page selector to choose the intended Page, then reconnect.

## Safety

- OAuth state values are random, short-lived (10 minutes), stored as SHA-256
  hashes, and consumed once.
- Tokens are encrypted at rest; raw tokens are never sent to Telegram.
- Connecting accounts does not upload, schedule, or publish videos.
- This change only adds Meta account connection. Meta media publishing still
  requires its own queue integration and explicit per-post approval; do not
  treat a successful connection as proof that Facebook/Instagram publishing
  is already enabled.
