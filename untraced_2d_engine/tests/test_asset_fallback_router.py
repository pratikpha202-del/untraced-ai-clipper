import tempfile
import unittest

from untraced_2d_engine.asset_fallback_router import route_asset_delivery


class AssetFallbackRouterTests(unittest.TestCase):
    def test_permitted_remote_embed_wins_without_download(self):
        result = route_asset_delivery(
            {"status": "remote_ready", "url": "https://cdn.example.org/clip.webm", "embed_permitted": True},
            ["https://itch.io/game/example"], tempfile.mkdtemp(),
            importer=lambda *_: self.fail("remote route should not download"),
        )
        self.assertEqual(result["status"], "remote_ready")
        self.assertEqual(result["storage_mode"], "metadata_only")

    def test_remote_denied_falls_back_to_first_approved_public_pack(self):
        def importer(url, output):
            return {"status": "imported", "path": "/tmp/pack", "manifest": {"license_status": "approved"}}
        result = route_asset_delivery(
            {"status": "remote_denied"}, ["https://itch.io/game/example"],
            tempfile.mkdtemp(), importer=importer,
        )
        self.assertEqual(result["status"], "downloaded_imported")
        self.assertTrue(result["needs_visual_style_qc"])

    def test_failed_license_gate_moves_to_native_engine_not_pending(self):
        def importer(url, output):
            raise ValueError("unknown license")
        result = route_asset_delivery(
            None, ["https://itch.io/game/example"], tempfile.mkdtemp(), importer=importer,
        )
        self.assertEqual(result["status"], "native_engine_or_asset_generation_required")
        self.assertEqual(result["storage_mode"], "no_third_party_media_imported")

    def test_http_candidate_is_rejected(self):
        result = route_asset_delivery(None, ["http://example.org/a"], tempfile.mkdtemp())
        self.assertEqual(result["attempted"][0]["status"], "rejected")


if __name__ == "__main__":
    unittest.main()
