import unittest
from urllib.parse import parse_qs, urlparse

from services.google_drive import (
    DRIVE_SCOPE,
    authorization_url,
    connected,
    disconnect,
)


class GoogleDriveOAuthTests(unittest.TestCase):
    def test_authorization_requests_only_drive_file_and_basic_identity(self):
        session = {}
        config = {
            "client_id": "client-id",
            "client_secret": "client-secret",
            "redirect_uri": "https://example.test/",
        }
        url = authorization_url(config, session)
        params = parse_qs(urlparse(url).query)
        self.assertEqual(params["scope"][0], "openid email " + DRIVE_SCOPE)
        self.assertEqual(params["access_type"][0], "offline")
        self.assertEqual(params["code_challenge_method"][0], "S256")
        self.assertTrue(session["drive_oauth_state"].startswith("drive_"))
        self.assertTrue(session["drive_pkce_verifier"])

    def test_disconnect_clears_session_credentials_and_folder_cache(self):
        session = {
            "google_drive_token": {"access_token": "secret"},
            "google_drive_folder_id": "folder-id",
            "google_drive_oauth_url": "https://example.test/",
        }
        disconnect(session)
        self.assertNotIn("google_drive_token", session)
        self.assertNotIn("google_drive_folder_id", session)
        self.assertNotIn("google_drive_oauth_url", session)


if __name__ == "__main__":
    unittest.main()
