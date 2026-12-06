import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class RemoteAssetBridgePolicyTests(unittest.TestCase):
    def setUp(self):
        self.registry = json.loads((ROOT / "remote_asset_sources.json").read_text(encoding="utf-8"))

    def test_remote_first_mode_does_not_download_or_cache_by_default(self):
        defaults = self.registry["defaults"]
        self.assertFalse(defaults["download_assets"])
        self.assertFalse(defaults["persist_source_media"])
        self.assertFalse(defaults["cache_remote_media"])
        self.assertTrue(defaults["use_native_engine_for_motion"])

    def test_itch_rss_is_discovery_only_not_remote_rendering(self):
        source = next(item for item in self.registry["providers"] if item["id"] == "itch-public-rss")
        self.assertIn("public_catalogue_discovery", source["capabilities"])
        self.assertIn("not an asset streaming", " ".join(source["limitations"]))

    def test_itch_api_requires_user_oauth_and_is_not_remote_renderer(self):
        source = next(item for item in self.registry["providers"] if item["id"] == "itch-oauth-api")
        self.assertEqual(source["auth"], "user_oauth_authorization_code_pkce")
        self.assertEqual(source["media_access"], "download_endpoints_only_not_remote_render")

    def test_unknown_sources_fail_closed_without_scraping_or_download(self):
        safety = self.registry["safety"]
        self.assertIn("scrape_private_or_session_only_content", safety["forbidden_remote_operations"])
        self.assertIn("mark_unavailable", safety["unknown_capability_behavior"])

    def test_only_metadata_is_persisted(self):
        storage = self.registry["runtime_contract"]["storage"]
        self.assertIn("Do not persist third-party image/video bytes", storage)


if __name__ == "__main__":
    unittest.main()
