import base64
import tempfile
import unittest
import zipfile
from pathlib import Path
from io import BytesIO

from PIL import Image

from untraced_2d_engine.asset_bundle_importer import (
    BundleImportError, detect_license, ingest_archive, _safe_member,
)


def tiny_png():
    buffer = BytesIO()
    Image.new("RGBA", (2, 3), (255, 0, 0, 128)).save(buffer, format="PNG")
    return buffer.getvalue()


class AssetBundleImporterTests(unittest.TestCase):
    def test_cc0_is_auto_approved(self):
        result = detect_license("Released under Creative Commons Zero (CC0).")
        self.assertEqual(result.license_id, "CC0-1.0")
        self.assertEqual(result.status, "approved")

    def test_cc_by_requires_attribution(self):
        result = detect_license("Creative Commons Attribution 4.0 International")
        self.assertEqual(result.license_id, "CC-BY-4.0")
        self.assertTrue(result.attribution_required)

    def test_unknown_free_badge_is_not_a_license(self):
        result = detect_license("This asset is free to download and use.")
        self.assertEqual(result.status, "quarantine")
        self.assertIsNone(result.license_id)

    def test_noncommercial_overrides_cc0_claim(self):
        result = detect_license("CC0 asset, personal use only; non-commercial.")
        self.assertEqual(result.status, "rejected")

    def test_sharealike_is_quarantined_for_review(self):
        result = detect_license("Creative Commons Attribution-ShareAlike 4.0")
        self.assertEqual(result.status, "quarantine")

    def test_path_traversal_is_rejected(self):
        with self.assertRaises(BundleImportError):
            _safe_member("../../outside.png")

    def test_archive_import_writes_hashes_dimensions_and_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "pack.zip"
            with zipfile.ZipFile(archive, "w") as bundle:
                bundle.writestr("hero/walk_01.png", tiny_png())
                bundle.writestr("background/room.png", tiny_png())
            result = ingest_archive(archive, root / "out", {
                "pack_id": "sample", "title": "Sample Pack", "creator": "Artist",
                "source_url": "https://kenney.nl/assets",
                "license_id": "CC0-1.0", "license_evidence": "CC0-1.0",
            })
            manifest = result["manifest"]
            self.assertEqual(result["status"], "imported")
            self.assertEqual(manifest["license_status"], "approved")
            self.assertEqual(len(manifest["files"]), 2)
            self.assertTrue(all(len(item["sha256"]) == 64 for item in manifest["files"]))
            self.assertTrue(all(item["width"] == 2 and item["height"] == 3 for item in manifest["files"]))
            self.assertTrue(all(item["has_alpha"] for item in manifest["files"]))
            self.assertEqual(manifest["animation_clips"], {})

    def test_unknown_license_cannot_be_imported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "pack.zip"
            with zipfile.ZipFile(archive, "w") as bundle:
                bundle.writestr("hero.png", tiny_png())
            with self.assertRaises(BundleImportError):
                ingest_archive(archive, root / "out", {
                    "source_url": "https://kenney.nl/assets", "license_id": "UNKNOWN"
                })


if __name__ == "__main__":
    unittest.main()
