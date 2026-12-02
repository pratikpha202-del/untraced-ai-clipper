import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from services.google_drive import (
    DRIVE_SCOPE,
    authorization_url,
    connected,
    disconnect,
    delete_file,
    delete_project_files,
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

    def test_delete_file_only_deletes_untraced_owned_files(self):
        session, config = {}, {"client_id": "id"}
        with patch("services.google_drive._request") as request:
            request.return_value.json.return_value = {
                "id": "owned-id", "appProperties": {"untraced_key": "projects/p/video.mp4"}
            }
            self.assertTrue(delete_file("owned-id", session, config))
            self.assertEqual(request.call_count, 2)
            self.assertEqual(request.call_args_list[1].args[2], "DELETE")

        with patch("services.google_drive._request") as request:
            request.return_value.json.return_value = {"id": "original-id", "appProperties": {}}
            self.assertFalse(delete_file("original-id", session, config))
            self.assertEqual(request.call_count, 1)

    def test_project_cleanup_deduplicates_and_reports_failures(self):
        with patch("services.google_drive.delete_file", side_effect=[True, False, RuntimeError("network")]) as delete:
            result = delete_project_files(["a", "a", "b", "c"], {}, {})
        self.assertEqual(result, {"deleted": ["a"], "skipped": ["b"], "failed": ["c"]})
        self.assertEqual(delete.call_count, 3)

    def test_disconnect_clears_session_credentials_and_folder_cache(self):
        session = {
            "google_drive_token": {"access_token": "secret"},
            "google_drive_folder_id": "legacy-folder-id",
            "google_drive_private_folder_id": "private-folder-id",
            "google_drive_oauth_url": "https://example.test/",
        }
        disconnect(session)
        self.assertNotIn("google_drive_token", session)
        self.assertNotIn("google_drive_folder_id", session)
        self.assertNotIn("google_drive_private_folder_id", session)
        self.assertNotIn("google_drive_oauth_url", session)


if __name__ == "__main__":
    unittest.main()
