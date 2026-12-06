import hashlib
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "render-runner"))

from animation_assets import safe_asset_destination, download_private_drive_character_asset



class FakeDownloadResponse:
    def __init__(self, content, headers=None, status=200):
        self.content = content
        self.headers = headers or {}
        self.status_code = status
        self.ok = 200 <= status < 300

    def json(self):
        return {"error": "not_found"}


class FakeDownloadSession:
    def __init__(self, content, content_type):
        self.content = content
        self.content_type = content_type
        self.calls = []

    def get(self, url, *, headers=None, params=None, timeout=None):
        self.calls.append((url, headers, params, timeout))
        return FakeDownloadResponse(self.content, {
            "content-type": self.content_type,
            "x-content-sha256": hashlib.sha256(self.content).hexdigest(),
        })


class Owned2DRenderContractTests(unittest.TestCase):
    def test_asset_paths_are_kept_inside_project_root(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            target = safe_asset_destination(root, "characters/lead/head.png")
            self.assertEqual(target, root / "characters" / "lead" / "head.png")
            self.assertTrue(root.resolve() in target.parents)

    def test_absolute_parent_and_windows_paths_are_rejected(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for unsafe in ("../outside.png", "characters/../../outside.png",
                           "/tmp/outside.png", r"characters\\head.png"):
                with self.subTest(path=unsafe):
                    with self.assertRaises(ValueError):
                        safe_asset_destination(root, unsafe)


    def test_private_drive_png_is_downloaded_only_after_sha256_and_mime_validation(self):
        content = b"\\x89PNG\\r\\n\\x1a\\n" + b"test-image-payload"
        digest = hashlib.sha256(content).hexdigest()
        session = FakeDownloadSession(content, "image/png")
        with TemporaryDirectory() as directory:
            target = Path(directory) / "characters" / "mira" / "head.png"
            result = download_private_drive_character_asset(
                worker_url="https://worker.example", token="runner-token",
                project_id="project_1234567890123456", user_id="123456789",
                character_id="mira", asset_type="rig_part", asset_name="head",
                expected_sha256=digest, destination=target, session=session,
            )
            self.assertEqual(result.read_bytes(), content)
            self.assertEqual(session.calls[0][2]["asset_name"], "head")

    def test_private_drive_asset_rejects_hash_mismatch_without_writing_file(self):
        content = b"\\x89PNG\\r\\n\\x1a\\n" + b"changed"
        session = FakeDownloadSession(content, "image/png")
        with TemporaryDirectory() as directory:
            target = Path(directory) / "head.png"
            with self.assertRaisesRegex(RuntimeError, "SHA-256"):
                download_private_drive_character_asset(
                    worker_url="https://worker.example", token="runner-token",
                    project_id="project_1234567890123456", user_id="123456789",
                    character_id="mira", asset_type="rig_part", asset_name="head",
                    expected_sha256="0" * 64, destination=target, session=session,
                )
            self.assertFalse(target.exists())

    def test_private_drive_manifest_requires_valid_identity_locked_json(self):
        content = json.dumps({"identity_lock": True, "character_id": "mira"}).encode()
        digest = hashlib.sha256(content).hexdigest()
        session = FakeDownloadSession(content, "application/json")
        with TemporaryDirectory() as directory:
            target = Path(directory) / "manifest.json"
            result = download_private_drive_character_asset(
                worker_url="https://worker.example", token="runner-token",
                project_id="project_1234567890123456", user_id="123456789",
                character_id="mira", asset_type="manifest", asset_name="character_asset_manifest",
                expected_sha256=digest, destination=target, session=session,
            )
            self.assertEqual(json.loads(result.read_text())["identity_lock"], True)

    def test_private_drive_asset_rejects_unsafe_path_and_missing_hash(self):
        content = b"\\x89PNG\\r\\n\\x1a\\n" + b"image"
        digest = hashlib.sha256(content).hexdigest()
        session = FakeDownloadSession(content, "image/png")
        with TemporaryDirectory() as directory:
            with self.assertRaises(ValueError):
                download_private_drive_character_asset(
                    worker_url="https://worker.example", token="runner-token",
                    project_id="project_1234567890123456", user_id="123456789",
                    character_id="mira", asset_type="rig_part", asset_name="head",
                    expected_sha256="", destination=Path(directory) / "../outside.png",
                    session=session,
                )




if __name__ == "__main__":
    unittest.main()
