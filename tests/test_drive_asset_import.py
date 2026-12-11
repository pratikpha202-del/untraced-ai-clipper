import base64
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from services.drive_asset_import import import_selected_assets


from io import BytesIO
from PIL import Image


def make_png() -> bytes:
    buffer = BytesIO()
    Image.new("RGBA", (1, 1), (255, 0, 0, 255)).save(buffer, format="PNG")
    return buffer.getvalue()



class DriveAssetImportTests(unittest.TestCase):
    def setUp(self):
        global PNG
        PNG = make_png()
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.project = Path(self.temp.name) / "project-1"
        self.project.mkdir()
        (self.project / "project.json").write_text(
            json.dumps({"project_id": "project-1", "topic": "test"}),
            encoding="utf-8",
        )
        self.session = {"google_drive_selected_library_folder_id": "folder-1"}
        self.config = {"client_id": "test"}

    def _metadata(self, file_id="image-1", **overrides):
        value = {
            "id": file_id,
            "name": "cinematic_background.png",
            "mimeType": "image/png",
            "size": str(len(PNG)),
            "parents": ["folder-1"],
            "webViewLink": "https://drive.google.com/file/d/" + file_id,
        }
        value.update(overrides)
        return value

    def test_downloads_valid_image_and_registers_it_in_project_manifest(self):
        def write_image(file_id, destination, session, config):
            Path(destination).write_bytes(PNG)
            return destination

        with patch("services.drive_asset_import.get_file_metadata", return_value=self._metadata()), \
             patch("services.drive_asset_import.download_file", side_effect=write_image):
            result = import_selected_assets(
                [{"id": "image-1", "name": "cinematic_background.png"}],
                str(self.project), self.session, self.config,
            )

        self.assertEqual(len(result["imported"]), 1)
        item = result["imported"][0]
        self.assertEqual(item["role"], "background_reference")
        local = self.project / item["local_path"]
        self.assertTrue(local.is_file())
        manifest = json.loads((self.project / "project.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["library_asset_count"], 1)
        self.assertTrue((self.project / manifest["library_assets_manifest"]).is_file())

    def test_skips_non_image_and_wrong_parent_without_download(self):
        metadata = [
            self._metadata("audio-1", mimeType="audio/mpeg"),
            self._metadata("outside-1", parents=["other-folder"]),
        ]
        with patch("services.drive_asset_import.get_file_metadata", side_effect=metadata), \
             patch("services.drive_asset_import.download_file") as download:
            result = import_selected_assets(
                [{"id": "audio-1"}, {"id": "outside-1"}],
                str(self.project), self.session, self.config,
            )
        self.assertEqual(len(result["imported"]), 0)
        self.assertEqual([x["reason"] for x in result["skipped"]], [
            "unsupported_type", "not_in_selected_folder"
        ])
        download.assert_not_called()

    def test_rejects_missing_project_and_oversized_batch(self):
        with self.assertRaisesRegex(ValueError, "Create or open"):
            import_selected_assets([{"id": "image-1"}], str(self.project / "missing"), self.session, self.config)
        with self.assertRaisesRegex(ValueError, "no more than"):
            import_selected_assets([{"id": str(i)} for i in range(31)], str(self.project), self.session, self.config)

    def test_rejects_corrupt_image_and_cleans_partial_file(self):
        def write_bad(file_id, destination, session, config):
            Path(destination).write_bytes(b"not-an-image")
        with patch("services.drive_asset_import.get_file_metadata", return_value=self._metadata()), \
             patch("services.drive_asset_import.download_file", side_effect=write_bad):
            with self.assertRaises(Exception):
                import_selected_assets(
                    [{"id": "image-1"}], str(self.project), self.session, self.config
                )
        asset_dir = self.project / "assets" / "drive_library"
        self.assertEqual(list(asset_dir.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
