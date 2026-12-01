import unittest
from unittest.mock import Mock, patch

from services.social_accounts import verify_instagram_profile_url, verify_youtube_channel_url


class SocialAccountVerificationTests(unittest.TestCase):
    def test_youtube_handle_is_resolved_by_public_data_api(self):
        response = Mock()
        response.json.return_value = {"items": [{
            "id": "UC1234567890123456789012",
            "snippet": {"title": "UNTRACED"},
        }]}
        response.raise_for_status = Mock()
        with patch("requests.get", return_value=response) as get:
            result = verify_youtube_channel_url(
                "https://youtube.com/@pratikuntraced?si=abc",
                {"YOUTUBE_API_KEY": "test-key"},
            )
        self.assertTrue(result["verified"])
        self.assertEqual(result["title"], "UNTRACED")
        self.assertEqual(get.call_args.kwargs["params"]["forHandle"], "@pratikuntraced")

    def test_youtube_rejects_non_youtube_urls(self):
        with self.assertRaisesRegex(ValueError, "official profile URL"):
            verify_youtube_channel_url("https://example.com/@fake", {"YOUTUBE_API_KEY": "x"})

    def test_youtube_requires_api_key(self):
        with self.assertRaisesRegex(RuntimeError, "YOUTUBE_API_KEY"):
            verify_youtube_channel_url("https://youtube.com/@pratikuntraced", {})

    def test_instagram_without_meta_credentials_only_validates_url(self):
        result = verify_instagram_profile_url(
            "https://instagram.com/pratik.untraced/",
            {},
        )
        self.assertFalse(result["verified"])
        self.assertEqual(result["username"], "pratik.untraced")

    def test_instagram_matches_meta_professional_account(self):
        response = Mock()
        response.json.return_value = {
            "id": "123", "username": "pratik.untraced", "account_type": "BUSINESS"
        }
        response.raise_for_status = Mock()
        secrets = {"INSTAGRAM_USER_ID": "123", "INSTAGRAM_ACCESS_TOKEN": "secret"}
        with patch("requests.get", return_value=response):
            result = verify_instagram_profile_url(
                "https://www.instagram.com/pratik.untraced/", secrets
            )
        self.assertTrue(result["verified"])
        self.assertEqual(result["account_type"], "BUSINESS")

    def test_instagram_rejects_mismatched_meta_account(self):
        response = Mock()
        response.json.return_value = {
            "id": "123", "username": "different.account", "account_type": "BUSINESS"
        }
        response.raise_for_status = Mock()
        with patch("requests.get", return_value=response):
            with self.assertRaisesRegex(RuntimeError, "not @pratik.untraced"):
                verify_instagram_profile_url(
                    "https://instagram.com/pratik.untraced/",
                    {"INSTAGRAM_USER_ID": "123", "INSTAGRAM_ACCESS_TOKEN": "secret"},
                )

    def test_instagram_rejects_reel_url_as_profile(self):
        with self.assertRaisesRegex(ValueError, "profile URL"):
            verify_instagram_profile_url("https://instagram.com/reel/abc123/", {})


if __name__ == "__main__":
    unittest.main()
