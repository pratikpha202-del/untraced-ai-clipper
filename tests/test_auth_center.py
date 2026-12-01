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
        self.assertIn(statuses["YouTube publishing"], {"Needs OAuth client setup", "Ready to connect"})


    def test_permission_policy_is_least_privilege_and_has_fallbacks(self):
        from services.auth_center import permission_policy

        policies = permission_policy()
        services = {item["service"] for item in policies}
        self.assertTrue({
            "UNTRACED account", "Gemini", "Cloud storage (R2)",
            "Google Flow", "YouTube"
        }.issubset(services))
        for item in policies:
            self.assertTrue(item["access"].strip())
            self.assertTrue(item["when"].strip())
            self.assertTrue(item["fallback"].strip())
        account = next(item for item in policies if item["service"] == "UNTRACED account")
        self.assertIn("openid, email, profile", account["access"])
        youtube = next(item for item in policies if item["service"] == "YouTube")
        self.assertIn("Separate", youtube["access"])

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
