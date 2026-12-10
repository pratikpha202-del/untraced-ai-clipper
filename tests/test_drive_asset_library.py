import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from services.drive_asset_library import import_pack_to_drive


class PrivateDriveAssetLibraryTests(unittest.TestCase):
    def test_import_uploads_pack_manifest_and_license_evidence_into_quarantine(self):
        def fake_import(url, output_root):
            root = Path(output_root) / "demo-anime-pack"
            (root / "characters").mkdir(parents=True)
            (root / "characters" / "hero.png").write_bytes(b"png")
            manifest = {
                "pack_id": "demo-anime-pack",
                "title": "Demo anime pack",
                "source_url": url,
                "creator": "Artist",
                "license_id": "CC0-1.0",
                "license_status": "approved",
                "license_evidence": "Explicit CC0-1.0 declaration.",
                "attribution_required": False,
                "attribution_text": "",
                "files": [{"path": "characters/hero.png"}],
            }
            (root / "untraced_bundle_manifest.json").write_text(
                json.dumps(manifest), encoding="utf-8"
            )
            return {"status": "imported", "path": str(root), "manifest": manifest}

        with patch("services.drive_asset_library.import_from_page", side_effect=fake_import), \
             patch("services.drive_asset_library.ensure_folder",
                   side_effect=lambda name, key, session, config, parent=None: key) as folders, \
             patch("services.drive_asset_library.upload_file", return_value="drive-file-id") as upload:
            result = import_pack_to_drive(
                "https://itch.io/demo-pack",
                {"google_drive_token": {"access_token": "session-only"}},
                {"client_id": "id"},
            )

        self.assertEqual(result["status"], "uploaded_quarantine")
        self.assertEqual(result["files_uploaded"], 3)
        self.assertEqual(result["license_id"], "CC0-1.0")
        self.assertTrue(all("asset-vault/quarantine/demo-anime-pack" in call.args[1]
                            for call in upload.call_args_list))
        self.assertEqual(upload.call_count, 3)
        self.assertGreaterEqual(folders.call_count, 3)

    def test_import_requires_connected_drive_session_token(self):
        with self.assertRaisesRegex(RuntimeError, "Connect Google Drive"):
            import_pack_to_drive("https://itch.io/demo-pack", {}, {})


if __name__ == "__main__":
    unittest.main()
