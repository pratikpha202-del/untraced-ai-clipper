import unittest
from unittest.mock import patch

from services.auth_center import integration_status


class AuthCenterTests(unittest.TestCase):
    def test_master_login_does_not_claim_flow_or_youtube_connected(self):
        with patch("services.auth_center._logged_in", return_value=True), \
             patch("services.auth_center._auth_configured", return_value=True), \
             patch("services.storage.storage_configured", return_value=True):
            statuses = {item["service"]: item["status"] for item in integration_status()}
        self.assertEqual(statuses["Google account"], "Signed in")
        self.assertEqual(statuses["Google Flow"], "Browser session required")
        self.assertEqual(statuses["YouTube publishing"], "Not integrated")

    def test_missing_credentials_are_reported(self):
        with patch("services.auth_center._logged_in", return_value=False), \
             patch("services.auth_center._auth_configured", return_value=False), \
             patch("services.auth_center._setting", return_value=""), \
             patch("services.storage.storage_configured", return_value=False):
            statuses = {item["service"]: item["status"] for item in integration_status()}
        self.assertEqual(statuses["Google account"], "Not configured")
        self.assertEqual(statuses["Gemini API"], "Needs API key")
        self.assertEqual(statuses["Cloud storage (R2)"], "Needs R2 credentials")


if __name__ == "__main__":
    unittest.main()
