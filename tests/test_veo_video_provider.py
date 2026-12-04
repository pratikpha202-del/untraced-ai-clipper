"""Unit tests for the Vertex AI Veo reference-video adapter."""
from __future__ import annotations

import base64
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from services.veo_video_provider import VideoProviderError, VeoReferenceVideoProvider


class FakeCredentials:
    valid = True
    token = "test-token"


class FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


class VeoProviderTests(unittest.TestCase):
    def setUp(self):
        self.session = Mock()
        self.provider = VeoReferenceVideoProvider(
            project_id="test-project",
            output_uri="gs://private-bucket/untraced/",
            credentials=FakeCredentials(),
            session=self.session,
            allow_paid_generation=True,
            sleep=lambda _: None,
            monotonic=iter([0, 1, 2, 3, 4, 5]).__next__,
        )
        self.temp = tempfile.TemporaryDirectory()
        self.image = Path(self.temp.name) / "character.png"
        self.image.write_bytes(b"png-test-data")

    def tearDown(self):
        self.temp.cleanup()

    def test_paid_generation_is_blocked_by_default(self):
        blocked = VeoReferenceVideoProvider(
            project_id="test-project", output_uri="gs://private-bucket/out",
            credentials=FakeCredentials(), session=self.session,
        )
        with self.assertRaisesRegex(VideoProviderError, "zero-paid policy"):
            blocked.submit("A scene", [self.image])
        self.session.post.assert_not_called()

    def test_submit_uses_ga_model_and_encodes_reference(self):
        self.session.post.return_value = FakeResponse({
            "name": "projects/test-project/locations/us-central1/models/operations/op-1"
        })
        result = self.provider.submit(
            "A character turns toward the window, then smiles.",
            [self.image],
            aspect_ratio="9:16",
            seed=7,
        )
        self.assertEqual(result["status"], "submitted")
        request = self.session.post.call_args.kwargs["json"]
        reference = request["instances"][0]["referenceImages"][0]
        self.assertEqual(reference["referenceType"], "asset")
        self.assertEqual(
            base64.b64decode(reference["image"]["bytesBase64Encoded"]),
            b"png-test-data",
        )
        self.assertEqual(request["parameters"]["durationSeconds"], 8)
        self.assertEqual(request["parameters"]["seed"], 7)
        self.assertEqual(request["parameters"]["storageUri"], "gs://private-bucket/untraced/")

    def test_rejects_more_than_three_references(self):
        with self.assertRaises(VideoProviderError):
            self.provider.submit("A scene", [self.image] * 4)

    def test_rejects_non_image_file(self):
        file_path = Path(self.temp.name) / "notes.txt"
        file_path.write_text("not an image")
        with self.assertRaises(VideoProviderError):
            self.provider.submit("A scene", [file_path])

    def test_poll_returns_operation(self):
        operation = "projects/test-project/locations/us-central1/publishers/google/models/veo-3.1-fast-generate-001/operations/op-1"
        self.session.post.return_value = FakeResponse({"done": False, "name": operation})
        result = self.provider.poll(operation)
        self.assertFalse(result["done"])
        self.assertEqual(
            self.session.post.call_args.kwargs["json"],
            {"operationName": operation},
        )

    def test_wait_returns_gcs_video_uri(self):
        operation = "projects/test-project/locations/us-central1/publishers/google/models/veo-3.1-fast-generate-001/operations/op-1"
        self.session.post.return_value = FakeResponse({
            "done": True,
            "response": {"videos": [{"gcsUri": "gs://private-bucket/out/scene.mp4"}]},
        })
        result = self.provider.wait(operation)
        self.assertEqual(result["video_uri"], "gs://private-bucket/out/scene.mp4")
        self.assertEqual(result["status"], "completed")

    def test_requires_private_gcs_output_uri(self):
        with self.assertRaises(VideoProviderError):
            VeoReferenceVideoProvider(
                project_id="test-project",
                output_uri="https://example.com/video.mp4",
                credentials=FakeCredentials(),
                session=self.session,
            )


if __name__ == "__main__":
    unittest.main()
