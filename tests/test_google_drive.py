import unittest
import time
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from services.google_drive import (
    DRIVE_SCOPE,
    authorization_url,
    _open_oauth_state,
    connected,
    disconnect,
    delete_file,
    delete_project_files,
)


class GoogleDriveOAuthTests(unittest.TestCase):
    @staticmethod
    def _fernet_key():
        from cryptography.fernet import Fernet
        return Fernet.generate_key().decode("ascii")

    def test_authorization_requests_only_drive_file_and_basic_identity(self):
        session = {}
        config = {
            "client_id": "client-id",
            "client_secret": "client-secret",
            "redirect_uri": "https://example.test/",
        }
        with patch.dict("os.environ", {"OAUTH_TOKEN_ENCRYPTION_KEY": self._fernet_key()}):
            url = authorization_url(config, session)
            params = parse_qs(urlparse(url).query)
            self.assertEqual(params["scope"][0], "openid email " + DRIVE_SCOPE)
            self.assertEqual(params["access_type"][0], "offline")
            self.assertEqual(params["code_challenge_method"][0], "S256")
            state = params["state"][0]
            self.assertTrue(state.startswith("drive_"))
            # OAuth callback state must survive a brand-new Streamlit session.
            self.assertNotIn("drive_oauth_state", session)
            self.assertNotIn("drive_pkce_verifier", session)
            self.assertTrue(_open_oauth_state(state[len("drive_"):]))

    def test_drive_oauth_defaults_to_root_callback_not_master_oidc_callback(self):
        from services.google_drive import drive_oauth_config
        config = drive_oauth_config({
            "auth": {
                "client_id": "master-client",
                "client_secret": "master-secret",
                "redirect_uri": "https://example.test/oauth2callback",
            }
        })
        self.assertEqual(config["redirect_uri"], "https://untraced-ai-clipper-ceyr6wzur8vijldxauysqe.streamlit.app/")

    def test_drive_oauth_allows_explicit_drive_callback_override(self):
        from services.google_drive import drive_oauth_config
        config = drive_oauth_config({
            "auth": {"client_id": "master-client", "client_secret": "master-secret"},
            "google_drive_oauth": {"redirect_uri": "https://example.test/drive-callback"},
        })
        self.assertEqual(config["redirect_uri"], "https://example.test/drive-callback")

    def test_session_only_oauth_uses_existing_master_cookie_secret(self):
        from services.google_drive import _seal_oauth_state
        with patch("services.drive_token_store._setting", return_value=""), \
             patch("services.google_drive._streamlit_cookie_secret", return_value="stable-master-secret"):
            sealed = _seal_oauth_state("session-only-verifier")
            self.assertEqual(_open_oauth_state(sealed), "session-only-verifier")

    def test_oauth_state_rejects_tampering_and_expiry(self):
        from services.google_drive import _seal_oauth_state
        key = self._fernet_key()
        with patch.dict("os.environ", {"OAUTH_TOKEN_ENCRYPTION_KEY": key}):
            sealed = _seal_oauth_state("pkce-verifier")
            self.assertEqual(_open_oauth_state(sealed), "pkce-verifier")
            self.assertIsNone(_open_oauth_state(sealed[:-4] + "xxxx"))

            with patch("services.google_drive.time.time", return_value=time.time() + 601):
                self.assertIsNone(_open_oauth_state(sealed))

    def test_callback_distinguishes_missing_code_from_invalid_state(self):
        from services.google_drive import handle_oauth_callback
        config = {
            "client_id": "client-id",
            "client_secret": "client-secret",
            "redirect_uri": "https://example.test/",
        }
        self.assertIn(
            "callback_missing_code",
            handle_oauth_callback({}, {"state": "drive_test"}, config),
        )
        with patch.dict("os.environ", {"OAUTH_TOKEN_ENCRYPTION_KEY": self._fernet_key()}):
            self.assertIn(
                "state_invalid_or_expired",
                handle_oauth_callback({}, {"state": "drive_not-a-valid-token", "code": "x"}, config),
            )


    def test_list_folder_files_returns_page_and_next_token(self):
        from services.google_drive import list_folder_files
        response = type("Response", (), {"json": lambda self: {
            "files": [
                {"id": "image-1", "name": "background.png", "mimeType": "image/png"},
                {"id": "folder-1", "name": "nested", "mimeType": "application/vnd.google-apps.folder"},
            ],
            "nextPageToken": "next-token",
        }})()
        with patch("services.google_drive._request", return_value=response) as request:
            result = list_folder_files("selected-folder", {}, {"client_id": "id"}, page_size=100)
        self.assertEqual([x["id"] for x in result["files"]], ["image-1", "folder-1"])
        self.assertEqual(result["next_page_token"], "next-token")
        params = request.call_args.kwargs["params"]
        self.assertIn("'selected-folder' in parents", params["q"])
        self.assertEqual(params["pageSize"], 100)
        self.assertIn("thumbnailLink", params["fields"])

    def test_list_folder_files_uses_page_token_and_rejects_invalid_folder(self):
        from services.google_drive import list_folder_files
        response = type("Response", (), {"json": lambda self: {"files": []}})()
        with patch("services.google_drive._request", return_value=response) as request:
            list_folder_files("folder-1", {}, {"client_id": "id"}, page_token="page-2")
        self.assertEqual(request.call_args.kwargs["params"]["pageToken"], "page-2")
        with self.assertRaisesRegex(ValueError, "valid Google Drive folder"):
            list_folder_files("../bad", {}, {"client_id": "id"})

    def test_verify_connection_makes_live_about_request_and_checks_account(self):
        from services.google_drive import verify_connection
        session = {"google_drive_token": {"account_email": "patya@example.com"}}
        response = type("Response", (), {"json": lambda self: {
            "user": {"emailAddress": "patya@example.com", "displayName": "Patya"},
            "storageQuota": {"usage": "123"},
        }})()
        with patch("services.google_drive._request", return_value=response) as request:
            result = verify_connection(session, {"client_id": "id"})
        self.assertEqual(result["email"], "patya@example.com")
        self.assertEqual(result["display_name"], "Patya")
        self.assertEqual(request.call_args.args[2], "GET")
        self.assertTrue(request.call_args.args[3].endswith("/about"))

    def test_verify_connection_rejects_account_mismatch(self):
        from services.google_drive import verify_connection
        session = {"google_drive_token": {"account_email": "one@example.com"}}
        response = type("Response", (), {"json": lambda self: {
            "user": {"emailAddress": "other@example.com"}
        }})()
        with patch("services.google_drive._request", return_value=response):
            with self.assertRaisesRegex(RuntimeError, "did not match"):
                verify_connection(session, {"client_id": "id"})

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


    def test_ensure_folder_creates_nested_app_owned_folder(self):
        from services.google_drive import ensure_folder
        session, config = {}, {"client_id": "id"}
        with patch("services.google_drive._request") as request:
            request.return_value.json.side_effect = [
                {"files": []},
                {"id": "folder-123", "name": "quarantine"},
            ]
            folder_id = ensure_folder(
                "quarantine", "asset-vault/quarantine", session, config, "parent-123"
            )
        self.assertEqual(folder_id, "folder-123")
        self.assertEqual(request.call_count, 2)
        metadata = request.call_args.kwargs["json"]
        self.assertEqual(metadata["parents"], ["parent-123"])
        self.assertEqual(metadata["appProperties"]["untraced_key"], "asset-vault/quarantine")

    def test_ensure_folder_reuses_existing_owned_folder(self):
        from services.google_drive import ensure_folder
        with patch("services.google_drive._request") as request:
            request.return_value.json.return_value = {
                "files": [{"id": "existing-folder", "mimeType": "application/vnd.google-apps.folder"}]
            }
            result = ensure_folder("bundles", "asset-vault/bundles", {}, {"client_id": "id"})
        self.assertEqual(result, "existing-folder")
        self.assertEqual(request.call_count, 1)

    def test_upload_file_places_new_file_in_requested_folder(self):
        import tempfile
        from pathlib import Path
        from services.google_drive import upload_file
        with tempfile.TemporaryDirectory() as directory:
            local = Path(directory) / "sample.png"
            local.write_bytes(b"image-bytes")
            with patch("services.google_drive._request") as request:
                search = type("Response", (), {"json": lambda self: {"files": []}})()
                start = type("Response", (), {
                    "headers": {"Location": "https://www.googleapis.com/upload/drive/v3/files/session"}
                })()
                complete = type("Response", (), {"json": lambda self: {"id": "uploaded-id"}})()
                request.side_effect = [search, start, complete]
                result = upload_file(
                    str(local), "asset-vault/pack/sample.png", {}, {"client_id": "id"},
                    parent_folder_id="pack-folder"
                )
            self.assertEqual(result, "uploaded-id")
            self.assertEqual(request.call_count, 3)
            metadata = request.call_args_list[1].kwargs["json"]
            self.assertEqual(metadata["parents"], ["pack-folder"])


if __name__ == "__main__":
    unittest.main()
