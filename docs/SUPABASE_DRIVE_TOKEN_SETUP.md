# Persistent Google Drive connection (Supabase Free)

This optional backend prevents Google Drive OAuth from being lost when the
Streamlit app starts a fresh session. It does not replace Google OAuth and it
does not grant Drive access without the user's consent. Google Drive can still
connect for the active session without Supabase; OAuth state uses the existing
private `auth.cookie_secret` as its encryption-key fallback.

## One-time setup

1. Create a Supabase project on the Free plan. Free projects may pause after
   inactivity; this is not a guaranteed always-on service.
2. In the Supabase SQL Editor, run the SQL in
   `supabase/migrations/20261210_create_untraced_oauth_tokens.sql`.
3. In Project Settings → API, copy the Project URL and the **service_role**
   secret key. Keep the service-role key private; never use it in browser code,
   GitHub source, Telegram, or chat.
4. In Streamlit Community Cloud → app → Settings → Secrets, add:

```toml
SUPABASE_URL = "https://YOUR-PROJECT.supabase.co"
SUPABASE_SERVICE_ROLE_KEY = "YOUR-SERVICE-ROLE-KEY"
OAUTH_TOKEN_ENCRYPTION_KEY = "GENERATE-A-FERNET-KEY"
```

Generate a Fernet key locally with:
```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

5. Save Secrets and reboot the Streamlit app. Connect Google Drive once. The
   app verifies that the Drive Google account matches the signed-in UNTRACED
   account, encrypts the token with Fernet, and stores only ciphertext plus a
   one-way account hash in Supabase.
6. Open a fresh app session and confirm the Drive connection restores
   automatically before using Asset Library.

## Security and limits

- The Supabase service-role key is used only server-side. The database has RLS
  enabled and no anon/authenticated policies; do not expose this key to clients.
- OAuth tokens are Fernet-encrypted before database writes. The encryption key
  stays in Streamlit Secrets and is not stored in Supabase.
- The account email is not stored in the table; a SHA-256 account hash scopes
  each row, and the decrypted token's account email is checked on restore.
- Disconnect Google Drive deletes its persisted token record. Revoking access
  at Google remains available from the Google Account security page.
- Supabase Free quotas and pause/backup policies can change. If the database is
  paused or unreachable, Drive remains available for the current session only;
  no paid fallback is activated.
- `OAUTH_TOKEN_ENCRYPTION_KEY` is required for persistent token storage. If it
  is absent, session-only OAuth state is encrypted using the existing
  `auth.cookie_secret`; this does not make the Drive connection persistent.
- Never paste credentials into ChatGPT or commit them to GitHub.
