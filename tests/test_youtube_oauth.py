import unittest
from urllib.parse import parse_qs, urlparse

from services.youtube_oauth import (
    YOUTUBE_UPLOAD_SCOPE,
    authorization_url,
    handle_oauth_callback,
    oauth_configured,
    youtube_oauth_config,
)


class YouTubeOAuthTests(unittest.TestCase):
    def setUp(self):
        self.config = {
            "client_id": "client-id",
            "client_secret": "client-secret",
            "redirect_uri": "https://studio.example.com/",
        }

    def test_config_requires_separate_client_credentials(self):
        self.assertTrue(oauth_configured(self.config))
        self.assertFalse(oauth_configured({"client_id": "x", "client_secret": "", "redirect_uri": "x"}))
        self.assertEqual(youtube_oauth_config({}), {
            "client_id": "", "client_secret": "", "redirect_uri": ""
        })

    def test_authorization_uses_only_youtube_upload_scope_and_pkce(self):
        session = {}
        url = authorization_url(self.config, session)
        query = parse_qs(urlparse(url).query)
        self.assertEqual(query["scope"], [YOUTUBE_UPLOAD_SCOPE])
        self.assertEqual(query["code_challenge_method"], ["S256"])
        self.assertTrue(session["youtube_pkce_verifier"])
        self.assertTrue(query["state"][0] == session["youtube_oauth_state"])
        self.assertEqual(query["access_type"], ["offline"])

    def test_callback_rejects_state_mismatch_without_network_request(self):
        session = {
            "youtube_oauth_state": "expected",
            "youtube_pkce_verifier": "verifier",
            "youtube_pkce_challenge": "challenge",
        }
        message = handle_oauth_callback(session, {"code": "authorization-code", "state": "wrong"}, self.config)
        self.assertIn("could not be verified", message)
        self.assertNotIn("youtube_oauth_token", session)

    def test_declined_consent_keeps_publishing_disabled(self):
        session = {"youtube_oauth_state": "expected", "youtube_pkce_verifier": "v"}
        message = handle_oauth_callback(session, {"error": "access_denied"}, self.config)
        self.assertIn("not approved", message)
        self.assertNotIn("youtube_oauth_token", session)


if __name__ == "__main__":
    unittest.main()
