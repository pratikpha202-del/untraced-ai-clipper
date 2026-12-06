import base64
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from PIL import Image

from untraced_2d_engine.cloudflare_image_generator import (
    CloudflareWorkersAIImageGenerator,
    FreeWorkersAIQuotaExceeded,
    WorkersAIGenerationError,
)


class CloudflareImageGeneratorTests(unittest.TestCase):
    @staticmethod
    def png(size=(512, 512)):
        image = Image.new("RGBA", size, (245, 245, 245, 255))
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        return buffer.getvalue()

    def generator(self, response):
        session = Mock()
        session.post.return_value = response
        return CloudflareWorkersAIImageGenerator(
            worker_url="https://worker.example", token="private-token",
            project_id="project_1234567890123456", user_id="123456789",
            session=session,
        ), session

    def test_reference_is_resized_below_cloudflare_512_pixel_input_limit(self):
        image_bytes = self.png()
        response = Mock(status_code=200, ok=True)
        response.json.return_value = {"image": base64.b64encode(image_bytes).decode("ascii")}
        generator, session = self.generator(response)
        with tempfile.TemporaryDirectory() as temp:
            reference = Path(temp) / "reference.png"
            reference.write_bytes(image_bytes)
            result = generator(prompt="Generate a matching rig part", reference_image=reference)
        payload = session.post.call_args.kwargs["json"]
        decoded = base64.b64decode(payload["reference_image_base64"])
        with Image.open(io.BytesIO(decoded)) as prepared:
            self.assertLess(prepared.width, 512)
            self.assertLess(prepared.height, 512)
        self.assertLessEqual(len(decoded), 1_400_000)
        self.assertEqual(payload["reference_mime_type"], "image/png")
        self.assertTrue(result.startswith(b"\x89PNG\r\n\x1a\n"))

    def test_canonical_reference_call_uses_prompt_only_route(self):
        response = Mock(status_code=200, ok=True)
        response.json.return_value = {"image": base64.b64encode(self.png((64, 64))).decode("ascii")}
        generator, session = self.generator(response)
        generator(prompt="Create canonical character reference", reference_image=None)
        payload = session.post.call_args.kwargs["json"]
        self.assertNotIn("reference_image_base64", payload)
        self.assertEqual(payload["prompt"], "Create canonical character reference")

    def test_free_neuron_exhaustion_raises_pause_signal_without_fallback(self):
        response = Mock(status_code=429, ok=False)
        response.json.return_value = {"error": "workers_ai_daily_neuron_limit"}
        generator, session = self.generator(response)
        with self.assertRaises(FreeWorkersAIQuotaExceeded):
            generator(prompt="Create rig part", reference_image=None)
        self.assertEqual(session.post.call_count, 1)

    def test_invalid_worker_image_payload_fails_closed(self):
        response = Mock(status_code=200, ok=True)
        response.json.return_value = {"image": "not-base64"}
        generator, _ = self.generator(response)
        with self.assertRaises(WorkersAIGenerationError):
            generator(prompt="Create reference", reference_image=None)


if __name__ == "__main__":
    unittest.main()
