from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from services.instagram import (
    create_reel_container,
    get_reel_container_status,
    publish_reel,
)


class FakeResponse:
    def __init__(self, body, status_code=200):
        self._body = body
        self.status_code = status_code
        self.ok = 200 <= status_code < 300

    def json(self):
        return self._body


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        return self.responses.pop(0)


class InstagramPublishingTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {
            "INSTAGRAM_USER_ID": "123456",
            "INSTAGRAM_ACCESS_TOKEN": "test-token",
            "INSTAGRAM_GRAPH_API_VERSION": "v25.0",
        })
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_create_reel_container_requires_public_url(self):
        with self.assertRaisesRegex(ValueError, "public HTTP"):
            create_reel_container("/tmp/reel.mp4", "caption")

    def test_create_reel_container_uses_reels_media_type(self):
        session = FakeSession([FakeResponse({"id": "container-1"})])
        result = create_reel_container(
            "https://cdn.example/reel.mp4", "caption", session=session
        )
        self.assertEqual(result, "container-1")
        method, url, kwargs = session.calls[0]
        self.assertEqual(method, "POST")
        self.assertTrue(url.endswith("/v25.0/123456/media"))
        self.assertEqual(kwargs["data"]["media_type"], "REELS")
        self.assertEqual(kwargs["data"]["video_url"], "https://cdn.example/reel.mp4")
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer test-token")

    def test_get_reel_container_status(self):
        session = FakeSession([FakeResponse({"status_code": "FINISHED", "status": "ready"})])
        result = get_reel_container_status("container-1", session=session)
        self.assertEqual(result["status_code"], "FINISHED")
        self.assertEqual(session.calls[0][2]["params"]["fields"], "status_code,status")

    def test_publish_reel_waits_until_finished_then_publishes(self):
        session = FakeSession([
            FakeResponse({"id": "container-1"}),
            FakeResponse({"status_code": "IN_PROGRESS"}),
            FakeResponse({"status_code": "FINISHED"}),
            FakeResponse({"id": "media-1"}),
        ])
        waits = []
        result = publish_reel(
            "https://cdn.example/reel.mp4", "caption", session=session,
            sleep_fn=waits.append, poll_interval=3,
        )
        self.assertEqual(result, {
            "container_id": "container-1",
            "media_id": "media-1",
            "status": "published",
        })
        self.assertEqual(waits, [3])
        self.assertEqual(session.calls[-1][0], "POST")
        self.assertTrue(session.calls[-1][1].endswith("/v25.0/123456/media_publish"))
        self.assertEqual(session.calls[-1][2]["data"], {"creation_id": "container-1"})

    def test_publish_reel_does_not_publish_after_processing_error(self):
        session = FakeSession([
            FakeResponse({"id": "container-1"}),
            FakeResponse({"status_code": "ERROR", "status": "Unsupported video"}),
        ])
        with self.assertRaisesRegex(RuntimeError, "Unsupported video"):
            publish_reel(
                "https://cdn.example/reel.mp4", "caption", session=session,
                sleep_fn=lambda _: None,
            )
        self.assertEqual(len(session.calls), 2)

    def test_publish_reel_timeout_does_not_publish(self):
        session = FakeSession([
            FakeResponse({"id": "container-1"}),
            FakeResponse({"status_code": "IN_PROGRESS"}),
        ])
        with self.assertRaisesRegex(TimeoutError, "has not been published"):
            publish_reel(
                "https://cdn.example/reel.mp4", "caption", session=session,
                max_wait_seconds=0, sleep_fn=lambda _: None,
            )
        self.assertEqual(len(session.calls), 2)

    def test_publish_reel_requires_credentials(self):
        with patch.dict(os.environ, {
            "INSTAGRAM_USER_ID": "",
            "INSTAGRAM_ACCESS_TOKEN": "",
        }):
            with self.assertRaisesRegex(RuntimeError, "not configured"):
                publish_reel("https://cdn.example/reel.mp4", "caption")


if __name__ == "__main__":
    unittest.main()
