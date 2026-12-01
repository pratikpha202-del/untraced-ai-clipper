# YouTube HTTP 403 — diagnosis

The current repository has an internally inconsistent setup:

- `requirements.txt` installs `bgutil-ytdlp-pot-provider==2.0.2`.
- `services/youtube.py` sets `YTDLP_NO_PLUGINS=1`, which disables that plugin.
- The BGUTIL plugin's HTTP mode expects a provider service at `127.0.0.1:4416`; installing the Python plugin does not start that server.
- The code does not currently select the documented `mweb` client or verify that a GVS PO token was generated.

The current yt-dlp PO Token guide explains that YouTube requires GVS PO tokens for some clients and recommends a provider plugin. It also warns that a PO token does not guarantee success: datacenter IP restrictions can independently block requests.

Therefore, removing the plugin-disable environment variable alone is not a complete fix. The next implementation must choose and run one provider mode (script provider built into the worker, or a separate provider service), then verify verbose output contains a real token-generation line. Only after that should the media request be tested.

Do not add browser cookies to the public repository. If cookies are ever needed for a user's own authorized content, keep them private and account for YouTube's warning that use of account cookies with yt-dlp can carry account risk.
