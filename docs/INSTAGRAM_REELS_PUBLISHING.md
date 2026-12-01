# Instagram Reels publishing

UNTRACED can publish a Reel through Meta's Instagram Graph API (Facebook Login flow).

## Requirements

- An Instagram **Professional** account (Business or Creator) connected to a Facebook Page.
- A Meta developer app with the Instagram Graph API product configured.
- A Page access token that can publish content for the linked Instagram account. The app needs the appropriate permissions, including `instagram_basic` and `instagram_content_publish`; Meta may require additional Page permissions depending on the app's login and review setup.
- The Instagram professional account ID.
- A public HTTPS URL for the finished MP4/MOV. Meta fetches the video from that URL; a local file path, private Drive URL, or authenticated link is not sufficient.

## Configure Streamlit secrets

Add these values in Streamlit Community Cloud → App → Settings → Secrets. Never commit real credentials:

```toml
INSTAGRAM_USER_ID = "your-instagram-professional-account-id"
INSTAGRAM_ACCESS_TOKEN = "your-meta-page-access-token"
INSTAGRAM_GRAPH_API_VERSION = "v25.0"
```

The app does not ask for or store these credentials in its UI. It reads them from private Streamlit Secrets or environment variables.

## Publish

1. Generate a vertical Short/Reel in UNTRACED.
2. Host the MP4 at a public HTTPS URL that Meta can fetch.
3. Open the Instagram publishing expander below the generated vertical clips.
4. Enter the public video URL and caption, choose whether to share to Feed, then explicitly press **Publish Instagram Reel**.
5. UNTRACED creates a Reel container, waits until Meta reports `FINISHED`, and only then publishes it. If processing fails or times out, it does not call the publish endpoint.

The implementation uses Meta's container workflow: `POST /{ig-user-id}/media` with `media_type=REELS`, checks `status_code`, then calls `POST /{ig-user-id}/media_publish`. See [Meta's Instagram API collection](https://www.postman.com/meta/instagram/documentation/6yqw8pt/instagram-api).

## Current limitation

Automatic hosting of the generated local MP4 to a public media URL is not yet implemented. The user must provide a publicly reachable URL. The existing private Google Drive connection does not automatically make files public, and UNTRACED will not change Drive sharing permissions without explicit authorization.
