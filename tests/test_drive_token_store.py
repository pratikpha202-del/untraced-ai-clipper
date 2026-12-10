import unittest
from unittest.mock import patch
from cryptography.fernet import Fernet

from services import drive_token_store


class FakeResponse:
    def __init__(self, rows=None, status_code=200):
        self._rows = rows or []
        self.status_code = status_code

    def json(self):
        return self._rows

    def raise_for_status(self):
        return None


class DriveTokenStoreTests(unittest.TestCase):
    def setUp(self):
        self.key = Fernet.generate_key().decode("ascii")
        self.email = "owner@example.com"
        self.token = {
            "access_token": "access-secret",
            "refresh_token": "refresh-secret",
            "expires_at": 1234567890,
            "scope": drive_token_store.PROVIDER,
            "account_email": self.email,
        }

    def env(self):
        return patch.dict("os.environ", {
            "SUPABASE_URL": "https://example.supabase.co",
            "SUPABASE_SERVICE_ROLE_KEY": "server-only-key",
            "OAUTH_TOKEN_ENCRYPTION_KEY": self.key,
        })

    def test_encrypts_before_upsert_and_restores_only_same_account(self):
        with self.env():
            with patch.object(drive_token_store, "_account_email", return_value=self.email):
                with patch("requests.request", side_effect=[
                    FakeResponse(),
                    FakeResponse([{"ciphertext": drive_token_store._encrypted_record(self.token)}]),
                ]) as request:
                    self.assertTrue(drive_token_store.save_drive_token(self.token))
                    payload = request.call_args_list[0].kwargs["json"]
                    self.assertNotIn("refresh-secret", str(payload))
                    self.assertNotIn("access-secret", str(payload))
                    self.assertEqual(request.call_count, 2)
                with patch("requests.request", return_value=FakeResponse([
                    {"ciphertext": drive_token_store._encrypted_record(self.token)}
                ])):
                    self.assertEqual(drive_token_store.load_drive_token(), self.token)

    def test_refuses_account_mismatch(self):
        with self.env():
            with self.assertRaises(ValueError):
                drive_token_store.save_drive_token(self.token, email="other@example.com")

    def test_missing_refresh_token_is_not_persisted(self):
        with self.env():
            with patch.object(drive_token_store, "_account_email", return_value=self.email):
                with patch("requests.request", return_value=FakeResponse([])) as request:
                    token = dict(self.token)
                    token.pop("refresh_token")
                    self.assertFalse(drive_token_store.save_drive_token(token))
                    request.assert_called_once()

    def test_invalid_supabase_url_is_rejected(self):
        with patch.dict("os.environ", {
            "SUPABASE_URL": "http://not-tls.example",
            "SUPABASE_SERVICE_ROLE_KEY": "server-only-key",
            "OAUTH_TOKEN_ENCRYPTION_KEY": self.key,
        }):
            with patch.object(drive_token_store, "_account_email", return_value=self.email):
                self.assertFalse(drive_token_store.persistence_ready())


if __name__ == "__main__":
    unittest.main()
