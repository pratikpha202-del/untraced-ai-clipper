import unittest
from unittest.mock import patch
from cryptography.fernet import Fernet

from services import oauth_token_store


class FakeVault:
    def __init__(self):
        self.records = {}

    def get_json(self, key):
        return self.records.get(key)

    def put_json(self, key, payload):
        self.records[key] = payload

    def delete_object(self, key):
        return self.records.pop(key, None) is not None


class OAuthTokenStoreTests(unittest.TestCase):
    def setUp(self):
        self.key = Fernet.generate_key().decode("ascii")
        self.vault = FakeVault()

    def test_not_ready_without_encryption_key(self):
        with patch.object(oauth_token_store, "_setting", return_value=""):
            self.assertFalse(oauth_token_store.persistence_ready())

    def test_save_and_restore_encrypts_per_account_token(self):
        with patch.dict("os.environ", {"OAUTH_TOKEN_ENCRYPTION_KEY": self.key}):
            with patch.object(oauth_token_store, "persistence_ready", return_value=True):
                with patch.object(oauth_token_store, "_vault", return_value=self.vault):
                    with patch.object(oauth_token_store, "_email", return_value="owner@example.com"):
                        token = {"access_token": "secret-access", "refresh_token": "secret-refresh"}
                        self.assertTrue(oauth_token_store.save_oauth_token("youtube", token))
                        stored = self.vault.records[oauth_token_store._object_key("youtube", "owner@example.com")]
                        self.assertNotIn("secret-access", str(stored))
                        self.assertNotIn("secret-refresh", str(stored))
                        restored = oauth_token_store.restore_oauth_tokens({})
                        self.assertTrue(restored["youtube"])
                        loaded = oauth_token_store.load_oauth_token_data("youtube")
                        self.assertEqual(loaded, token)

    def test_verified_profile_is_persisted_encrypted(self):
        with patch.dict("os.environ", {"OAUTH_TOKEN_ENCRYPTION_KEY": self.key}):
            with patch.object(oauth_token_store, "persistence_ready", return_value=True):
                with patch.object(oauth_token_store, "_vault", return_value=self.vault):
                    with patch.object(oauth_token_store, "_email", return_value="owner@example.com"):
                        payload = {
                            "profile_url": "https://youtube.com/@creator",
                            "result": {"channel_id": "channel-1", "title": "Creator"},
                        }
                        self.assertTrue(oauth_token_store.save_verification("youtube", payload))
                        stored = self.vault.records[oauth_token_store._object_key("youtube_verification", "owner@example.com")]
                        self.assertNotIn("channel-1", str(stored))
                        self.assertEqual(oauth_token_store.load_verification("youtube"), payload)

    def test_accounts_use_separate_storage_keys(self):
        self.assertNotEqual(
            oauth_token_store._object_key("instagram", "one@example.com"),
            oauth_token_store._object_key("instagram", "two@example.com"),
        )

    def test_rejects_unknown_service(self):
        with self.assertRaises(ValueError):
            oauth_token_store._object_key("drive", "owner@example.com")


if __name__ == "__main__":
    unittest.main()
