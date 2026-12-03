"""Unit tests for the Gemini Omni reference-to-video adapter."""
from __future__ import annotations

import unittest
from unittest.mock import Mock

from services.gemini_omni_video_provider import (
    GeminiOmniReferenceVideoProvider,
    GeminiOmniVideoError,
)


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


class GeminiOmniProviderTests(unittest.TestCase):
    def setUp(self):
        self.session = Mock()
        self.provider = GeminiOmniReferenceVideoProvider(
            project_id="test-project",
            output_uri="gs://private-bucket/untraced/",
            credentials=FakeCredentials(),
            session=self.session,
            allow_paid_generation=True,
            sleep=lambda _: None,
            monotonic=iter([0, 1, 2, 3, 4, 5]).__next__,
        )

    def test_paid_generation_is_blocked_by_default(self):
        blocked = GeminiOmniReferenceVideoProvider(
            project_id="test-project", output_uri="gs://private-bucket/out",
            credentials=FakeCredentials(), session=self.session,
        )
        with self.assertRaisesRegex(GeminiOmniVideoError, "zero-paid policy"):
            blocked.submit("A scene", [{"type": "image", "uri": "gs://bucket/a.png", "mime_type": "image/png"}])
        self.session.post.assert_not_called()

    def test_submit_supports_image_and_video_references(self):
        self.session.post.return_value = FakeResponse({
            "id": "interaction-123",
            "status": "in_progress",
            "object": "interaction",
        })
        result = self.provider.submit(
            "A cinematic 2D anime shot: the character turns toward the window.",
            [
                {"type": "image", "uri": "gs://private-bucket/refs/hero.png", "mime_type": "image/png"},
                {"type": "video", "uri": "gs://private-bucket/refs/style.mp4", "mime_type": "video/mp4"},
            ],
            duration_seconds=12,
            aspect_ratio="9:16",
            resolution="1080p",
        )
        self.assertEqual(result["interaction_id"], "interaction-123")
        request = self.session.post.call_args.kwargs["json"]
        self.assertEqual(request["model"], "gemini-omni-1.2-flash")
        self.assertTrue(request["background"])
        self.assertEqual(request["generation_config"]["video_config"]["task"], "reference_to_video")
        self.assertEqual(request["response_format"][0]["duration"], "12s")
        self.assertEqual(request["input"][1]["type"], "image")
        self.assertEqual(request["input"][2]["type"], "video")

    def test_rejects_non_gcs_reference(self):
        with self.assertRaises(GeminiOmniVideoError):
            self.provider.submit(
                "A scene",
                [{"type": "image", "uri": "https://example.com/a.png", "mime_type": "image/png"}],
            )

    def test_rejects_invalid_reference_mime(self):
        with self.assertRaises(GeminiOmniVideoError):
            self.provider.submit(
                "A scene",
                [{"type": "image", "uri": "gs://bucket/a.gif", "mime_type": "image/gif"}],
            )

    def test_rejects_unsupported_duration(self):
        with self.assertRaises(GeminiOmniVideoError):
            self.provider.submit(
                "A scene",
                [{"type": "image", "uri": "gs://bucket/a.png", "mime_type": "image/png"}],
                duration_seconds=16,
            )

    def test_poll_reads_interaction(self):
        self.session.get.return_value = FakeResponse({"id": "interaction-123", "status": "in_progress"})
        result = self.provider.poll("interaction-123")
        self.assertEqual(result["status"], "in_progress")
        self.assertIn("/interactions/interaction-123", self.session.get.call_args.args[0])

    def test_wait_extracts_video_uri_from_model_output(self):
        self.session.get.return_value = FakeResponse({
            "id": "interaction-123",
            "status": "completed",
            "steps": [{
                "type": "model_output",
                "content": [{
                    "type": "video",
                    "uri": "gs://private-bucket/untraced/scene.mp4",
                    "mime_type": "video/mp4",
                }],
            }],
        })
        result = self.provider.wait("interaction-123")
        self.assertEqual(result["video_uri"], "gs://private-bucket/untraced/scene.mp4")

    def test_requires_private_gcs_output(self):
        with self.assertRaises(GeminiOmniVideoError):
            GeminiOmniReferenceVideoProvider(
                project_id="test-project",
                output_uri="https://example.com/out",
                credentials=FakeCredentials(),
                session=self.session,
            )


if __name__ == "__main__":
    unittest.main()
