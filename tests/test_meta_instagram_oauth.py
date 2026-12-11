import unittest
from cryptography.fernet import Fernet
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlparse

from services.meta_instagram_oauth import (
    authorization_url, configured, handle_callback, meta_instagram_config,
)


class MetaInstagramOAuthTests(unittest.TestCase):
    def setUp(self):
        state_cipher = Fernet(Fernet.generate_key())
        self.state_patch = patch("services.oauth_state._fernet", return_value=state_cipher)
        self.state_patch.start()
        self.addCleanup(self.state_patch.stop)
        self.config = {
            "app_id": "app-123",
            "app_secret": "private",
            "config_id": "config-456",
            "redirect_uri": "https://example.streamlit.app/",
            "graph_version": "v25.0",
        }

    def test_config_reads_private_meta_block(self):
        config = meta_instagram_config({"meta_instagram": self.config})
        self.assertTrue(configured(config))
        self.assertEqual(config["config_id"], "config-456")

    def test_authorization_url_uses_config_id_and_csrf_state(self):
        session = {}
        url = authorization_url(self.config, session)
        query = parse_qs(urlparse(url).query)
        self.assertEqual(urlparse(url).hostname, "www.facebook.com")
        self.assertEqual(query["client_id"], ["app-123"])
        self.assertEqual(query["config_id"], ["config-456"])
        self.assertEqual(query["redirect_uri"], [self.config["redirect_uri"]])
        self.assertEqual(query["response_type"], ["code"])
        self.assertTrue(query["state"][0].startswith("meta_"))
        self.assertEqual(query["state"], [session["meta_instagram_oauth_state"]])

    def test_meta_handler_ignores_unrelated_oauth_callback(self):
        self.assertIsNone(handle_callback({}, {"code": "google-code", "state": "google-state"}, self.config))

    def test_callback_state_survives_a_fresh_streamlit_session(self):
        from services.oauth_state import create_state
        state = create_state("meta")
        token_response = Mock()
        token_response.ok = True
        token_response.json.return_value = {"access_token": "user-token"}
        pages_response = Mock()
        pages_response.ok = True
        pages_response.json.return_value = {"data": []}
        instagram_response = Mock()
        instagram_response.ok = True
        instagram_response.json.return_value = {"data": []}
        with patch("services.meta_instagram_oauth.requests.get", side_effect=[token_response, pages_response, instagram_response]):
            message = handle_callback({}, {"code": "meta-code", "state": state}, self.config)
        self.assertIn("no Facebook Pages", message)

    def test_callback_validates_state_then_resolves_assigned_instagram(self):
        session = {}
        authorization_url(self.config, session)
        state = session["meta_instagram_oauth_state"]
        token_response = Mock()
        token_response.json.return_value = {"access_token": "system-user-token"}
        token_response.raise_for_status = Mock()
        linked_response = Mock()
        linked_response.ok = True
        linked_response.json.return_value = {"instagram_business_account": {
            "id": "17840000000000000", "username": "untraced", "account_type": "BUSINESS"
        }}
        pages_response = Mock()
        pages_response.ok = True
        pages_response.json.return_value = {"data": [{"id": "page-1", "name": "UNTRACED Page", "access_token": "page-token"}]}
        with patch("services.meta_instagram_oauth.requests.get", side_effect=[token_response, pages_response, linked_response]) as get:
            message = handle_callback(session, {"code": "meta-code", "state": state}, self.config)
        self.assertIn("@untraced", message)
        self.assertEqual(session["instagram_oauth_token"]["access_token"], "page-token")
        self.assertEqual(session["instagram_oauth_token"]["user_id"], "17840000000000000")
        self.assertEqual(get.call_count, 3)
        self.assertTrue(get.call_args_list[1].args[0].endswith("/me/accounts"))
        self.assertTrue(get.call_args_list[2].args[0].endswith("/page-1"))
        self.assertEqual(session["facebook_oauth_token"]["page_id"], "page-1")


    def test_callback_exposes_multiple_linked_accounts_for_explicit_selection(self):
        session = {}
        authorization_url(self.config, session)
        state = session["meta_instagram_oauth_state"]
        token_response = Mock()
        token_response.json.return_value = {"access_token": "system-user-token"}
        pages_response = Mock()
        pages_response.ok = True
        pages_response.json.return_value = {"data": [
            {"id": "page-1", "name": "Page One", "access_token": "page-token-1"},
            {"id": "page-2", "name": "Page Two", "access_token": "page-token-2"},
        ]}
        linked_one = Mock()
        linked_one.ok = True
        linked_one.json.return_value = {"instagram_business_account": {
            "id": "ig-1", "username": "one", "account_type": "BUSINESS"
        }}
        linked_two = Mock()
        linked_two.ok = True
        linked_two.json.return_value = {"connected_instagram_account": {
            "id": "ig-2", "username": "two", "account_type": "CREATOR"
        }}
        with patch(
            "services.meta_instagram_oauth.requests.get",
            side_effect=[token_response, pages_response, linked_one, linked_two],
        ):
            message = handle_callback(session, {"code": "meta-code", "state": state}, self.config)
        self.assertIn("2 Facebook Pages found", message)
        self.assertEqual(
            [item["username"] for item in session["instagram_account_options"]],
            ["one", "two"],
        )
        self.assertEqual(
            [item["access_token"] for item in session["instagram_account_options"]],
            ["page-token-1", "page-token-2"],
        )
        self.assertNotIn("instagram_oauth_token", session)

    def test_callback_rejects_invalid_state_without_network_call(self):
        session = {"meta_instagram_oauth_state": "expected"}
        with patch("services.meta_instagram_oauth.requests.get") as get:
            message = handle_callback(session, {"code": "meta-code", "state": "meta_invalid"}, self.config)
        self.assertIn("could not be verified", message)
        get.assert_not_called()

    def test_callback_requires_exactly_one_assigned_instagram_account(self):
        session = {}
        authorization_url(self.config, session)
        state = session["meta_instagram_oauth_state"]
        token_response = Mock()
        token_response.json.return_value = {"access_token": "system-user-token"}
        token_response.raise_for_status = Mock()
        accounts_response = Mock()
        accounts_response.json.return_value = {"data": [
            {"id": "1", "username": "one"},
            {"id": "2", "username": "two"},
        ]}
        accounts_response.raise_for_status = Mock()
        pages_response = Mock()
        pages_response.ok = True
        pages_response.json.return_value = {"data": []}
        accounts_response = Mock()
        accounts_response.ok = True
        accounts_response.json.return_value = {"data": []}
        with patch("services.meta_instagram_oauth.requests.get", side_effect=[token_response, pages_response, accounts_response]):
            message = handle_callback(session, {"code": "meta-code", "state": state}, self.config)
        self.assertIn("no Facebook Pages", message)
        self.assertNotIn("instagram_oauth_token", session)


if __name__ == "__main__":
    unittest.main()
