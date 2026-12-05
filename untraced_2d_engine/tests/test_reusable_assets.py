import tempfile
import unittest
from pathlib import Path

from untraced_2d_engine.reusable_assets import AssetCatalogError, ReusableAssetCatalog


class ReusableAssetCatalogTests(unittest.TestCase):
    def test_register_search_and_reload_reusable_asset(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            asset = root / "backgrounds" / "campus.png"
            asset.parent.mkdir()
            asset.write_bytes(b"fake-png-bytes")
            catalog = ReusableAssetCatalog(root)
            record = catalog.register(
                "campus-morning", "backgrounds/campus.png", "background", "CC0",
                source="https://example.test/asset", tags=["college", "morning"],
            )
            self.assertEqual(record["category"], "background")
            self.assertEqual(catalog.find("background", ["college", "morning"])[0]["asset_id"], "campus-morning")
            self.assertEqual(catalog.validate(), [])
            reloaded = ReusableAssetCatalog(root)
            self.assertEqual(len(reloaded.find("background")), 1)

    def test_requires_verified_license_and_attribution(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "sprite.png").write_bytes(b"sprite")
            catalog = ReusableAssetCatalog(root)
            with self.assertRaises(AssetCatalogError):
                catalog.register("sprite", "sprite.png", "character", "UNKNOWN")
            with self.assertRaises(AssetCatalogError):
                catalog.register("sprite", "sprite.png", "character", "CC-BY")

    def test_rejects_path_traversal_and_missing_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            outside = Path(temp).parent / "outside.png"
            catalog = ReusableAssetCatalog(root)
            with self.assertRaises(AssetCatalogError):
                catalog.register("escape", "../outside.png", "prop", "CC0")
            with self.assertRaises(AssetCatalogError):
                catalog.register("missing", "missing.png", "prop", "CC0")

    def test_detects_modified_asset_bytes(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            asset = root / "sfx.wav"
            asset.write_bytes(b"original")
            catalog = ReusableAssetCatalog(root)
            catalog.register("cafe-ambience", "sfx.wav", "audio", "PROJECT-OWNED", tags=["cafe"])
            asset.write_bytes(b"changed")
            self.assertIn("cafe-ambience: file hash changed; re-review provenance", catalog.validate())


if __name__ == "__main__":
    unittest.main()
