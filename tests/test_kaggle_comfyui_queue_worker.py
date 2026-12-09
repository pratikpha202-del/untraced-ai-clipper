import unittest

from services.kaggle_comfyui_queue_worker import _mime, _multipart


class KaggleComfyUIQueueWorkerTests(unittest.TestCase):
    def test_detects_supported_image_signatures(self):
        self.assertEqual(_mime(b"\x89PNG\r\n\x1a\n" + b"x" * 16), "image/png")
        self.assertEqual(_mime(b"\xff\xd8\xff" + b"x" * 16), "image/jpeg")
        self.assertEqual(_mime(b"RIFF" + b"xxxx" + b"WEBP" + b"x" * 8), "image/webp")

    def test_rejects_unknown_image_signature(self):
        with self.assertRaises(ValueError):
            _mime(b"not-an-image")

    def test_multipart_uses_fixed_safe_filename_and_claim_fields(self):
        body, boundary = _multipart(
            {"job_id": "cui_" + "a" * 40, "claim_token": "claim"},
            b"\xff\xd8\xff" + b"x" * 16,
            "../../untrusted-name",
            "image/jpeg",
        )
        self.assertIn(b'filename="scene_keyframe.jpg"', body)
        self.assertIn(b'name="job_id"', body)
        self.assertIn(b'name="claim_token"', body)
        self.assertIn(boundary.encode(), body)


if __name__ == "__main__":
    unittest.main()
