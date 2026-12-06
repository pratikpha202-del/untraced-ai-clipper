import tempfile
import unittest

from untraced_2d_engine.asset_fallback_router import discover_itch_cc0_pack_pages, route_asset_delivery


class AssetFallbackRouterTests(unittest.TestCase):
    def test_permitted_remote_embed_wins_without_download(self):
        result = route_asset_delivery(
            {"status": "remote_ready", "url": "https://cdn.example.org/clip.webm", "embed_permitted": True},
            ["https://itch.io/game/example"], tempfile.mkdtemp(),
            importer=lambda *_: self.fail("remote route should not download"),
        )
        self.assertEqual(result["status"], "remote_ready")
        self.assertEqual(result["storage_mode"], "metadata_only")

    def test_remote_denied_defaults_to_native_engine_without_download_or_storage(self):
        result = route_asset_delivery(
            {"status": "remote_denied"}, ["https://itch.io/game/example"], tempfile.mkdtemp(),
            importer=lambda *_: self.fail("downloads are opt-in, not default"),
        )
        self.assertEqual(result["status"], "native_engine_or_asset_generation_required")
        self.assertEqual(result["storage_mode"], "no_third_party_media_imported")
        self.assertTrue(result["download_skipped"])

    def test_explicit_opt_in_downloads_only_approved_public_pack(self):
        def importer(url, output):
            return {"status": "imported", "path": "/tmp/pack", "manifest": {"license_status": "approved"}}
        result = route_asset_delivery(
            {"status": "remote_denied"}, ["https://itch.io/game/example"],
            tempfile.mkdtemp(), importer=importer, allow_download_fallback=True,
        )
        self.assertEqual(result["status"], "downloaded_imported")
        self.assertTrue(result["needs_visual_style_qc"])


    def test_download_fallback_requires_role_and_tag_match(self):
        def importer(url, output):
            return {
                "status": "imported", "path": "/tmp/pack",
                "manifest": {"license_status": "approved", "files": [
                    {"path": "background/forest.png", "role_candidate": "background_candidate"},
                    {"path": "characters/hero_walk.png", "role_candidate": "character_or_animation_candidate"},
                ]},
            }
        result = route_asset_delivery(
            {"status": "remote_denied"}, ["https://artist.itch.io/forest-pack"],
            tempfile.mkdtemp(), importer=importer, allow_download_fallback=True,
            required_role="background", required_tags=["forest"],
        )
        self.assertEqual(result["status"], "downloaded_imported")
        self.assertEqual(result["matched_files"][0]["path"], "background/forest.png")

    def test_failed_license_gate_moves_to_native_engine_not_pending(self):
        def importer(url, output):
            raise ValueError("unknown license")
        result = route_asset_delivery(
            None, ["https://itch.io/game/example"], tempfile.mkdtemp(),
            importer=importer, allow_download_fallback=True,
        )
        self.assertEqual(result["status"], "native_engine_or_asset_generation_required")
        self.assertEqual(result["storage_mode"], "no_third_party_media_imported")

    def test_public_itch_rss_discovers_matching_pages_but_not_licenses(self):
        feed = b"""<?xml version="1.0"?><rss><channel>
        <item><title>Ghost character sprite pack</title><description>2D horror sprites</description><link>https://artist.itch.io/ghost-pack</link></item>
        <item><title>Farm props</title><description>environment pack</description><link>https://maker.itch.io/farm-props</link></item>
        <item><title>Bad link</title><link>http://evil.example/game/a</link></item>
        </channel></rss>"""
        pages = discover_itch_cc0_pack_pages(["ghost", "horror"], fetcher=lambda _: feed)
        self.assertEqual(pages, ["https://artist.itch.io/ghost-pack"])

    def test_auto_discovery_download_fallback_requires_explicit_opt_in(self):
        feed = b"""<rss><channel><item><title>Haunted house</title><link>https://artist.itch.io/haunted-house</link></item></channel></rss>"""
        calls = []
        def importer(url, output):
            calls.append(url)
            return {"status": "imported", "path": "/tmp/haunted", "manifest": {"license_status": "approved"}}
        result = route_asset_delivery(
            {"status": "remote_denied"}, None, tempfile.mkdtemp(),
            scene_keywords=["haunted"], rss_fetcher=lambda _: feed, importer=importer,
            allow_download_fallback=True,
        )
        self.assertEqual(result["status"], "downloaded_imported")
        self.assertEqual(calls, ["https://artist.itch.io/haunted-house"])

    def test_http_candidate_is_rejected_when_downloads_are_opted_in(self):
        result = route_asset_delivery(
            None, ["http://example.org/a"], tempfile.mkdtemp(), allow_download_fallback=True,
        )
        self.assertEqual(result["attempted"][0]["status"], "rejected")


if __name__ == "__main__":
    unittest.main()
