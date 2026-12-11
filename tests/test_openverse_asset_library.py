import io
import unittest
from unittest.mock import patch

from PIL import Image

from services import openverse_asset_library as library


class _Response:
    def __init__(self, payload=None, content=None, headers=None):
        self._payload = payload
        self._content = content
        self.headers = headers or {}
    def raise_for_status(self):
        return None
    def json(self):
        return self._payload
    def iter_content(self, chunk_size):
        yield self._content


def _png():
    buffer = io.BytesIO()
    Image.new("RGB", (640, 360), "white").save(buffer, format="PNG")
    return buffer.getvalue()


class OpenverseDriveLibraryTests(unittest.TestCase):
    @patch.object(library, "upload_file", side_effect=["drive-image-id", "drive-manifest-id"])
    @patch.object(library, "ensure_folder", side_effect=["root", "quarantine", "openverse", "query"])
    @patch("requests.get")
    def test_imports_only_cc0_images_and_saves_manifest(self, get, ensure, upload):
        png = _png()
        get.side_effect = [
            _Response(payload={"results": [
                {"id": "good-1", "license": "cc0", "url": "https://cdn.example/good.png",
                 "foreign_landing_url": "https://example.org/good", "license_url": "https://creativecommons.org/publicdomain/zero/1.0/",
                 "title": "Forest", "creator": "Artist"},
                {"id": "bad-1", "license": "by-nc", "url": "https://cdn.example/bad.png",
                 "foreign_landing_url": "https://example.org/bad", "license_url": "https://example.org/license"}
            ]}),
            _Response(content=png, headers={"Content-Type": "image/png"}),
        ]
        result = library.import_openverse_to_drive(
            "forest background", {"google_drive_token": {"access_token": "test"}},
            {"client_id": "x"}, max_items=5
        )
        self.assertEqual(result["uploaded"], 1)
        self.assertEqual(result["failed"], 1)
        self.assertEqual(result["status"], "uploaded_quarantine")
        self.assertEqual(upload.call_count, 2)
        self.assertEqual(ensure.call_count, 4)

    def test_requires_drive_session(self):
        with self.assertRaisesRegex(RuntimeError, "Connect Google Drive"):
            library.import_openverse_to_drive("forest", {}, {})


if __name__ == "__main__":
    unittest.main()
