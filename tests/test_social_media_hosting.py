from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from services.storage import upload_social_media


class SocialMediaHostingTests(unittest.TestCase):
    def test_uploads_mp4_and_returns_short_lived_https_url_and_key(self):
        client = Mock()
        client.generate_presigned_url.return_value = "https://r2.example/signed/video.mp4?sig=temporary"
        with tempfile.NamedTemporaryFile(suffix=".mp4") as video:
            video.write(b"mp4-content")
            video.flush()
            with patch("services.storage._setting", side_effect=lambda key: "test-bucket" if key == "R2_BUCKET" else None), patch(
                "services.storage._client", return_value=client
            ):
                url, key = upload_social_media(video.name, expires_in=1800)

        self.assertTrue(url.startswith("https://"))
        self.assertTrue(key.startswith("temporary/social-publish/"))
        self.assertTrue(key.endswith(".mp4"))
        client.upload_file.assert_called_once()
        self.assertEqual(client.upload_file.call_args.kwargs["ExtraArgs"]["ContentType"], "video/mp4")
        client.generate_presigned_url.assert_called_once_with(
            "get_object",
            Params={"Bucket": "test-bucket", "Key": key},
            ExpiresIn=1800,
            HttpMethod="GET",
        )

    def test_rejects_missing_or_empty_video(self):
        with self.assertRaisesRegex(ValueError, "missing or empty"):
            upload_social_media("/tmp/not-a-real-video.mp4")

    def test_rejects_non_video_extension(self):
        with tempfile.NamedTemporaryFile(suffix=".png") as image:
            image.write(b"image")
            image.flush()
            with self.assertRaisesRegex(ValueError, "MP4 or MOV"):
                upload_social_media(image.name)

    def test_rejects_unreasonable_expiry(self):
        with tempfile.NamedTemporaryFile(suffix=".mp4") as video:
            video.write(b"mp4-content")
            video.flush()
            with self.assertRaisesRegex(ValueError, "between 5 minutes and 2 hours"):
                upload_social_media(video.name, expires_in=60)

    def test_deletes_uploaded_object_if_signing_fails(self):
        client = Mock()
        client.generate_presigned_url.side_effect = RuntimeError("signing failed")
        with tempfile.NamedTemporaryFile(suffix=".mp4") as video:
            video.write(b"mp4-content")
            video.flush()
            with patch("services.storage._setting", side_effect=lambda key: "test-bucket" if key == "R2_BUCKET" else None), patch(
                "services.storage._client", return_value=client
            ):
                with self.assertRaisesRegex(RuntimeError, "signing failed"):
                    upload_social_media(video.name)
        client.delete_object.assert_called_once()


if __name__ == "__main__":
    unittest.main()
