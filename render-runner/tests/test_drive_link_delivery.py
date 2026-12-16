"""Tests for private Drive-link delivery when a video exceeds Telegram upload size."""
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from telegram_media import send_drive_link


class DriveLinkDeliveryTests(unittest.TestCase):
    @patch("telegram_media.requests.post")
    def test_sends_private_drive_link_with_existing_approval_callbacks(self, post):
        response = Mock()
        response.json.return_value = {"ok": True, "result": {"message_id": 123}}
        post.return_value = response

        result = send_drive_link(
            "bot-token", 123456, "https://drive.google.com/file/d/private-id/view",
            {"topic": "Jagatil Rahasya", "render": {"revision": 2}}, "callback-ref", "16:9"
        )

        self.assertEqual(result["message_id"], 123)
        kwargs = post.call_args.kwargs
        self.assertTrue(post.call_args.args[0].endswith("/sendMessage"))
        self.assertIn("https://drive.google.com/file/d/private-id/view", kwargs["data"]["text"])
        keyboard = json.loads(kwargs["data"]["reply_markup"])
        callbacks = [button["callback_data"] for row in keyboard["inline_keyboard"] for button in row]
        self.assertIn("variant_approve:callback-ref:169:2", callbacks)
        self.assertIn("variant_reject:callback-ref:169:2", callbacks)
        response.raise_for_status.assert_called_once_with()

    def test_rejects_non_drive_link(self):
        with self.assertRaisesRegex(ValueError, "Google Drive view link"):
            send_drive_link("bot-token", 123456, "https://example.com/video.mp4", {}, "callback-ref")


if __name__ == "__main__":
    unittest.main()
