import unittest
from unittest.mock import patch

from services.auth_center import integration_status, load_permission_choices


class AuthCenterTests(unittest.TestCase):
    def test_master_login_does_not_claim_flow_or_youtube_connected(self):
        with patch("services.auth_center._logged_in", return_value=True), \
             patch("services.auth_center._auth_configured", return_value=True), \
             patch("services.storage.storage_configured", return_value=True):
            statuses = {item["service"]: item["status"] for item in integration_status()}
        self.assertEqual(statuses["Google account"], "Signed in")
        self.assertEqual(statuses["Google Flow"], "Browser session required")
        self.assertIn(statuses["YouTube publishing"], {"Needs OAuth client setup", "Ready to connect"})

    def test_switching_gmail_clears_previous_account_permission_state(self):
        import hashlib
        session = {
            "permission_choices_loaded": True,
            "permission_account_id": "old-account-hash",
            "permission_onboarding_complete": True,
            "permission_onboarding_version": 2,
            "permission_youtube_publishing": "allowed",
            "permission_gemini_ai": "denied",
            "youtube_oauth_token": {"access_token": "old-user-token"},
            "instagram_oauth_token": {"access_token": "old-instagram-token"},
            "facebook_pages": {"pages": [{"id": "old-page", "access_token": "old-page-token"}]},
            "social_youtube_verified": {"channel_id": "old-channel"},
            "social_youtube_profile_url": "https://youtube.com/@old",
            "social_youtube_profile_url_input": "https://youtube.com/@old",
            "social_instagram_verified": {"user_id": "old-profile"},
            "social_instagram_profile_url": "https://instagram.com/old",
            "social_instagram_profile_url_input": "https://instagram.com/old",
            "google_drive_token": {"access_token": "old-drive-token"},
        }
        with patch("services.auth_center._current_user_email", return_value="new@example.com"), \
             patch("services.storage.storage_configured", return_value=False):
            persistent = load_permission_choices(session)

        self.assertFalse(persistent)
        self.assertNotIn("permission_onboarding_complete", session)
        self.assertNotIn("permission_youtube_publishing", session)
        self.assertNotIn("permission_gemini_ai", session)
        self.assertNotIn("youtube_oauth_token", session)
        self.assertNotIn("instagram_oauth_token", session)
        self.assertNotIn("facebook_pages", session)
        for key in ("social_youtube_verified", "social_youtube_profile_url", "social_youtube_profile_url_input",
                    "social_instagram_verified", "social_instagram_profile_url", "social_instagram_profile_url_input"):
            self.assertNotIn(key, session)
        self.assertNotIn("google_drive_token", session)
        self.assertTrue(session["show_permission_centre"])
        self.assertEqual(
            session["permission_account_id"],
            hashlib.sha256(b"new@example.com").hexdigest(),
        )

    def test_same_gmail_reuses_loaded_permission_state_without_reprompting(self):
        import hashlib
        session = {
            "permission_choices_loaded": True,
            "permission_account_id": hashlib.sha256(b"user@example.com").hexdigest(),
            "permission_choices_persistent": True,
            "permission_onboarding_complete": True,
            "permission_gemini_ai": "allowed",
        }
        with patch("services.auth_center._current_user_email", return_value="user@example.com"), \
             patch("services.storage.get_json") as get_json, \
             patch("services.storage.storage_configured", return_value=True):
            persistent = load_permission_choices(session)

        self.assertTrue(persistent)
        self.assertTrue(session["permission_onboarding_complete"])
        self.assertEqual(session["permission_gemini_ai"], "allowed")
        get_json.assert_not_called()

    def test_onboarding_migration_does_not_reset_permission_step_on_rerun(self):
        from services.auth_center import initialize_permission_onboarding

        session = {
            "permission_onboarding_version": 1,
            "permission_onboarding_complete": True,
            "permission_step": 2,
        }
        initialize_permission_onboarding(session)
        self.assertFalse(session["permission_onboarding_complete"])
        self.assertEqual(session["permission_step"], 0)
        self.assertEqual(session["permission_onboarding_version"], 2)

        # Simulate the user choosing Allow and Streamlit rerunning the app.
        session["permission_step"] = 3
        initialize_permission_onboarding(session)
        self.assertEqual(session["permission_step"], 3)

    def test_completed_onboarding_is_not_reopened_by_session_rerun(self):
        from services.auth_center import initialize_permission_onboarding

        session = {
            "permission_onboarding_version": 2,
            "permission_onboarding_complete": True,
            "permission_step": 0,
            "show_permission_centre": False,
        }
        initialize_permission_onboarding(session)
        self.assertTrue(session["permission_onboarding_complete"])
        self.assertFalse(session["show_permission_centre"])

    def test_permission_policy_is_least_privilege_and_has_fallbacks(self):
        from services.auth_center import permission_policy

        policies = permission_policy()
        services = {item["service"] for item in policies}
        self.assertTrue({
            "UNTRACED account", "Gemini", "Google Drive storage",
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
        self.assertEqual(statuses["Google Drive storage"], "Ready to connect")
        self.assertEqual(statuses["Legacy background storage"], "Not configured (optional for Drive)")


if __name__ == "__main__":
    unittest.main()
