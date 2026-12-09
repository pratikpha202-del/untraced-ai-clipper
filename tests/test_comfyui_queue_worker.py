import unittest
import tempfile
from pathlib import Path

from PIL import Image

from services.comfyui_queue_worker import _mime, _multipart, _normalize_scene_jpeg, _build_reference_contact_sheet


class ComfyUIQueueWorkerTests(unittest.TestCase):
    def test_detects_supported_image_signatures(self):
        self.assertEqual(_mime(b"\x89PNG\r\n\x1a\n" + b"x" * 16), "image/png")
        self.assertEqual(_mime(b"\xff\xd8\xff" + b"x" * 16), "image/jpeg")
        self.assertEqual(_mime(b"RIFF" + b"xxxx" + b"WEBP" + b"x" * 8), "image/webp")

    def test_rejects_unknown_image_signature(self):
        with self.assertRaises(ValueError):
            _mime(b"not-an-image")

    def test_contact_sheet_handles_zero_to_four_locked_characters(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            refs = []
            for index in range(4):
                path = root / f"ref_{index}.png"
                Image.new("RGB", (80 + index * 10, 120), "white").save(path)
                refs.append(str(path))
            one = _build_reference_contact_sheet(refs[:1], root / "one.png")
            two = _build_reference_contact_sheet(refs[:2], root / "two.png")
            four = _build_reference_contact_sheet(refs, root / "four.png")
            blank = _build_reference_contact_sheet([], root / "blank.png")
            with Image.open(one) as image:
                self.assertEqual(image.size, (512, 512))
            with Image.open(two) as image:
                self.assertEqual(image.size, (1024, 512))
            with Image.open(four) as image:
                self.assertEqual(image.size, (1024, 1024))
            with Image.open(blank) as image:
                self.assertEqual(image.size, (512, 512))

    def test_normalizes_vertical_9_by_16_scene_to_jpeg(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "frame.png"
            Image.new("RGB", (90, 160), "white").save(path)
            data = _normalize_scene_jpeg(path)
            self.assertEqual(_mime(data), "image/jpeg")

    def test_crops_portrait_sdxl_frame_to_full_bleed_9_by_16(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "frame.png"
            Image.new("RGB", (768, 1024), "white").save(path)
            data = _normalize_scene_jpeg(path)
            output = Path(folder) / "normalized.jpg"
            output.write_bytes(data)
            with Image.open(output) as frame:
                self.assertEqual(frame.size, (576, 1024))
                self.assertAlmostEqual(frame.width / frame.height, 9 / 16, places=3)

    def test_rejects_landscape_scene_frame(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "frame.png"
            Image.new("RGB", (160, 90), "white").save(path)
            with self.assertRaisesRegex(ValueError, "must be portrait"):
                _normalize_scene_jpeg(path)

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
