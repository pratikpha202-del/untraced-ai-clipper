import unittest
from cryptography.fernet import Fernet
import sys
import tempfile
from pathlib import Path
from types import ModuleType
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlparse

from services.youtube_oauth import (
    YOUTUBE_UPLOAD_SCOPE,
    authorization_url,
    handle_oauth_callback,
    oauth_configured,
    youtube_oauth_config,
    publish_video,
)


class YouTubeOAuthTests(unittest.TestCase):
    def setUp(self):
        state_cipher = Fernet(Fernet.generate_key())
        self.state_patch = patch("services.oauth_state._fernet", return_value=state_cipher)
        self.state_patch.start()
        self.addCleanup(self.state_patch.stop)
        self.config = {
            "client_id": "client-id",
            "client_secret": "client-secret",
            "redirect_uri": "https://studio.example.com/",
        }

    def test_config_requires_separate_client_credentials(self):
        self.assertTrue(oauth_configured(self.config))
        self.assertFalse(oauth_configured({"client_id": "x", "client_secret": "", "redirect_uri": "x"}))
        self.assertEqual(youtube_oauth_config({}), {
            "client_id": "",
            "client_secret": "",
            "redirect_uri": "https://untraced-ai-clipper-ceyr6wzur8vijldxauysqe.streamlit.app/",
        })

    def test_youtube_uses_master_client_credentials_without_expanding_master_scopes(self):
        config = youtube_oauth_config({
            "auth": {"client_id": "master-id", "client_secret": "master-secret"},
            "youtube_oauth": {"redirect_uri": "https://studio.example.com/"},
        })
        self.assertEqual(config, {
            "client_id": "master-id",
            "client_secret": "master-secret",
            "redirect_uri": "https://studio.example.com/",
        })

    def test_authorization_uses_only_youtube_upload_scope_and_pkce(self):
        session = {}
        url = authorization_url(self.config, session)
        query = parse_qs(urlparse(url).query)
        self.assertEqual(query["scope"], [YOUTUBE_UPLOAD_SCOPE])
        self.assertEqual(query["code_challenge_method"], ["S256"])
        self.assertTrue(session["youtube_pkce_verifier"])
        self.assertTrue(query["state"][0].startswith("yt_"))
        self.assertTrue(query["state"][0] == session["youtube_oauth_state"])
        self.assertEqual(query["access_type"], ["offline"])

    def test_callback_rejects_state_mismatch_without_network_request(self):
        session = {
            "youtube_oauth_state": "expected",
            "youtube_pkce_verifier": "verifier",
            "youtube_pkce_challenge": "challenge",
        }
        message = handle_oauth_callback(session, {"code": "authorization-code", "state": "yt_invalid"}, self.config)
        self.assertIn("could not be verified", message)
        self.assertNotIn("youtube_oauth_token", session)

    def test_declined_consent_keeps_publishing_disabled(self):
        session = {"youtube_oauth_state": "expected", "youtube_pkce_verifier": "v"}
        message = handle_oauth_callback(session, {"error": "access_denied", "state": "yt_invalid"}, self.config)
        self.assertIn("not approved", message)
        self.assertNotIn("youtube_oauth_token", session)


    def test_callback_recovers_pkce_verifier_without_original_session(self):
        from services.oauth_state import create_state
        verifier = "persisted-pkce-verifier"
        state = create_state("youtube", {"verifier": verifier})
        response = Mock()
        response.json.return_value = {
            "access_token": "access-token", "refresh_token": "refresh-token",
            "expires_in": 3600, "scope": YOUTUBE_UPLOAD_SCOPE,
        }
        response.raise_for_status = Mock()
        fake_requests = ModuleType("requests")
        fake_requests.RequestException = Exception
        fake_requests.post = Mock(return_value=response)
        with patch("services.oauth_token_store.save_oauth_token", return_value=False), patch.dict(sys.modules, {"requests": fake_requests}):
            message = handle_oauth_callback({}, {"code": "auth-code", "state": state}, self.config)
        self.assertIn("YouTube connected", message)
        self.assertEqual(fake_requests.post.call_args.kwargs["data"]["code_verifier"], verifier)

    def test_resumable_upload_sends_bearer_token_and_defaults_to_private_metadata(self):
        fake_requests = ModuleType("requests")
        fake_requests.RequestException = Exception
        start_response = Mock()
        start_response.headers = {
            "Location": "https://www.googleapis.com/upload/youtube/v3/videos?upload_id=test"
        }
        upload_response = Mock()
        upload_response.json.return_value = {"id": "video123"}
        fake_requests.post = Mock(return_value=start_response)
        fake_requests.put = Mock(return_value=upload_response)
        start_response.raise_for_status = Mock()
        upload_response.raise_for_status = Mock()
        session = {
            "youtube_oauth_token": {
                "access_token": "access-token",
                "expires_at": __import__("time").time() + 3600,
            }
        }
        with tempfile.NamedTemporaryFile(suffix=".mp4") as video_file, patch.dict(sys.modules, {"requests": fake_requests}):
            video_file.write(b"fake-mp4-data")
            video_file.flush()
            result = publish_video(
                video_file.name, "A title", "A description", "private", session, self.config
            )
        self.assertEqual(result["video_id"], "video123")
        upload_headers = fake_requests.put.call_args.kwargs["headers"]
        self.assertEqual(upload_headers["Authorization"], "Bearer access-token")
        self.assertEqual(fake_requests.post.call_args.kwargs["json"]["status"]["privacyStatus"], "private")

    def test_resumable_upload_rejects_untrusted_upload_destination(self):
        fake_requests = ModuleType("requests")
        fake_requests.RequestException = Exception
        start_response = Mock()
        start_response.headers = {"Location": "https://attacker.example/upload"}
        fake_requests.post = Mock(return_value=start_response)
        start_response.raise_for_status = Mock()
        session = {
            "youtube_oauth_token": {
                "access_token": "access-token",
                "expires_at": __import__("time").time() + 3600,
            }
        }
        with tempfile.NamedTemporaryFile(suffix=".mp4") as video_file, patch.dict(sys.modules, {"requests": fake_requests}):
            video_file.write(b"fake-mp4-data")
            video_file.flush()
            with self.assertRaisesRegex(RuntimeError, "unexpected resumable upload destination"):
                publish_video(
                    video_file.name, "A title", "A description", "private", session, self.config
                )
        self.assertFalse(hasattr(fake_requests, "put"))


if __name__ == "__main__":
    unittest.main()
