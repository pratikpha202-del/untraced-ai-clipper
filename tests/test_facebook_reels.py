from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from services.facebook import get_reel_status, publish_reel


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


class FacebookReelsTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {
            "FACEBOOK_PAGE_ID": "page-123",
            "FACEBOOK_PAGE_ACCESS_TOKEN": "page-secret",
            "FACEBOOK_GRAPH_API_VERSION": "v27.0",
        })
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_publish_reel_initializes_uploads_and_finishes(self):
        with tempfile.TemporaryDirectory() as folder:
            video = Path(folder) / "clip.mp4"
            video.write_bytes(b"fake-mp4")
            session = FakeSession([
                FakeResponse({"video_id": "video-456", "upload_url": "https://rupload.facebook.com/video-upload/v27.0/video-456"}),
                FakeResponse({"success": True}),
                FakeResponse({"success": True}),
            ])
            result = publish_reel(str(video), "UNTRACED caption", title="UNTRACED", session=session)
        self.assertEqual(result["video_id"], "video-456")
        self.assertEqual(result["status"], "submitted")
        self.assertEqual(len(session.calls), 3)
        self.assertEqual(session.calls[0][2]["params"], {"upload_phase": "start"})
        self.assertEqual(session.calls[1][2]["headers"]["file_size"], "8")
        self.assertEqual(session.calls[1][2]["headers"]["Authorization"], "OAuth page-secret")
        self.assertEqual(session.calls[2][2]["params"]["upload_phase"], "finish")
        self.assertEqual(session.calls[2][2]["params"]["video_state"], "PUBLISHED")

    def test_missing_file_is_rejected_before_network(self):
        session = FakeSession([])
        with self.assertRaises(FileNotFoundError):
            publish_reel("/not/a/real/file.mp4", "caption", session=session)
        self.assertEqual(session.calls, [])

    def test_empty_description_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            video = Path(folder) / "clip.mp4"
            video.write_bytes(b"x")
            with self.assertRaisesRegex(ValueError, "description"):
                publish_reel(str(video), " ", session=FakeSession([]))

    def test_status_lookup(self):
        session = FakeSession([FakeResponse({"id": "video-456", "status": {"video_status": "processing"}})])
        result = get_reel_status("video-456", session=session)
        self.assertEqual(result["status"]["video_status"], "processing")
        self.assertIn("/video-456", session.calls[0][1])


if __name__ == "__main__":
    unittest.main()
