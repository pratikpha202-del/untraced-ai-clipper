# YouTube HTTP 403 — current implementation and verification

## Current behavior

1. Metadata extraction uses yt-dlp and Deno for JavaScript challenge support.
2. Download first tries the `web_safari` client, which can expose HLS formats that may not require GVS PO tokens.
3. If `BGUTIL_BASE_URL` is configured, the downloader then tries `mweb` with the BGUTIL HTTP provider plugin.
4. The downloader logs verbose yt-dlp diagnostics and reports each attempted client on failure.

## Required BGUTIL setup

Installing `bgutil-ytdlp-pot-provider` only installs the yt-dlp plugin. The provider itself must also be running. For HTTP mode it normally listens on port 4416. Deploy it as a private/internal service reachable by the downloader and set `BGUTIL_BASE_URL` in the app/worker environment. Keep it private; do not expose an unauthenticated token-generation endpoint to the public internet.

Verify verbose logs show the BGUTIL provider and a GVS token-generation line for the selected client before interpreting a later 403 as an IP restriction.

## What this does not guarantee

The yt-dlp PO Token guide states that missing GVS PO tokens can cause 403 responses, and that requests can also be blocked by IP reputation or other YouTube checks. A PO token is not a universal 403 bypass. The Streamlit Cloud runtime's egress IP and a real media download still need to be tested from the deployed runtime.

Do not commit browser cookies. If the user chooses to use cookies for content they are authorized to access, keep them private and understand the account/session risks.
