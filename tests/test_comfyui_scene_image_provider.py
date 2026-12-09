"""Contract tests for the authenticated ComfyUI scene-image provider."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from services.comfyui_scene_image_provider import (
    ComfyUISceneImageError, ComfyUISceneImageProvider,
)


class SceneImageProviderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.workflow = self.root / "workflow.json"
        self.workflow.write_text(json.dumps({"1": {"inputs": {
            "text": "__UNTRACED_PROMPT__",
            "image": "__UNTRACED_CHARACTER_REF_1__",
            "prefix": "__UNTRACED_OUTPUT_PREFIX__",
            "weight": "__UNTRACED_CHARACTER_REF_WEIGHT__",
        }}}))
        self.ref = self.root / "ref.png"
        self.ref.write_bytes(b"\x89PNG\r\n\x1a\n" + b"x" * 100)
        self.provider = ComfyUISceneImageProvider(
            "https://gpu.example.test", str(self.workflow), "test-token",
            timeout_seconds=2, poll_interval=0.001,
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_requires_https_for_remote_endpoint(self):
        with self.assertRaises(ValueError):
            ComfyUISceneImageProvider("http://gpu.example.test", str(self.workflow), "token")

    def test_requires_api_token(self):
        with self.assertRaises(ValueError):
            ComfyUISceneImageProvider("https://gpu.example.test", str(self.workflow), "")

    def test_generates_image_and_marks_qc_unreviewed(self):
        calls = []
        def request(path, data=None, content_type="application/json"):
            calls.append((path, data))
            if path == "/upload/image":
                return b'{"name":"ref.png"}'
            if path == "/prompt":
                payload = json.loads(data)
                node = payload["prompt"]["1"]["inputs"]
                self.assertEqual(node["text"], "cinematic anime scene")
                self.assertEqual(node["image"], "ref.png")
                self.assertEqual(node["weight"], 0.65)
                return b'{"prompt_id":"abc123"}'
            if path == "/history/abc123":
                return b'{"abc123":{"status":{"status_str":"success"},"outputs":{"9":{"images":[{"filename":"scene.png","type":"output"}]}}}}'
            if path.startswith("/view?"):
                return b"\x89PNG\r\n\x1a\n" + b"p" * 9000
            raise AssertionError(path)
        output = self.root / "scene.png"
        with patch.object(self.provider, "_request", side_effect=request):
            result = self.provider.generate(
                {"scene": 1, "image_prompt": "cinematic anime scene"},
                [str(self.ref)], str(output),
            )
        self.assertEqual(result["status"], "generated_unreviewed")
        self.assertEqual(result["visual_qc"], "not_performed")
        self.assertTrue(output.is_file())
        self.assertGreaterEqual(len(calls), 4)



    def test_multipart_filename_is_constant_not_user_controlled(self):
        unsafe = self.root / 'evil"\\r\\nX-Injected: yes.png'
        unsafe.write_bytes(self.ref.read_bytes())
        captured = {}
        def request(path, data=None, content_type="application/json"):
            captured["body"] = data
            return b'{"name":"ref.png"}'
        with patch.object(self.provider, "_request", side_effect=request):
            self.provider._upload_reference(unsafe)
        self.assertIn(b'filename="untraced_character_reference.png"', captured["body"])
        self.assertNotIn(b"X-Injected", captured["body"])

    def test_rejects_reference_with_non_image_bytes(self):
        self.ref.write_bytes(b"this is not a PNG")
        with self.assertRaises(ValueError):
            self.provider._upload_reference(self.ref)

    def test_refuses_workflow_that_ignores_canonical_character_reference(self):
        self.workflow.write_text(json.dumps({"1": {"inputs": {
            "text": "__UNTRACED_PROMPT__",
            "prefix": "__UNTRACED_OUTPUT_PREFIX__",
        }}}))
        with patch.object(self.provider, "_request") as request:
            with self.assertRaisesRegex(ComfyUISceneImageError, "reference-conditioning placeholder"):
                self.provider.generate(
                    {"scene": 1, "image_prompt": "scene"},
                    [str(self.ref)], str(self.root / "out.png"),
                )
        request.assert_not_called()

    def test_rejects_unresolved_character_reference_placeholders(self):
        self.workflow.write_text(json.dumps({"1": {"inputs": {
            "text": "__UNTRACED_PROMPT__",
            "image_a": "__UNTRACED_CHARACTER_REF_1__",
            "image_b": "__UNTRACED_CHARACTER_REF_2__",
            "prefix": "__UNTRACED_OUTPUT_PREFIX__",
            "weight": "__UNTRACED_CHARACTER_REF_WEIGHT__",
        }}}))
        with patch.object(self.provider, "_request", return_value=b'{"name":"ref.png"}') as request:
            with self.assertRaises(ComfyUISceneImageError):
                self.provider.generate(
                    {"scene": 1, "image_prompt": "scene"},
                    [str(self.ref)], str(self.root / "out.png"),
                )
        self.assertEqual(request.call_count, 1)

    def test_rejects_non_image_comfyui_output(self):
        def request(path, data=None, content_type="application/json"):
            if path == "/prompt":
                return b'{"prompt_id":"abc123"}'
            if path == "/history/abc123":
                return b'{"abc123":{"status":{"status_str":"success"},"outputs":{"9":{"images":[{"filename":"scene.png"}]}}}}'
            if path.startswith("/view?"):
                return b"not-an-image" + b"x" * 9000
            raise AssertionError(path)
        with patch.object(self.provider, "_request", side_effect=request):
            with self.assertRaises(ComfyUISceneImageError):
                self.provider.generate(
                    {"scene": 1, "image_prompt": "scene"}, [],
                    str(self.root / "invalid.png"),
                )

    def test_fails_closed_without_workflow(self):
        provider = ComfyUISceneImageProvider(
            "https://gpu.example.test", str(self.root / "missing.json"), "token"
        )
        with self.assertRaises(FileNotFoundError):
            provider.generate({"image_prompt": "scene"}, [], str(self.root / "out.png"))

    def test_rejects_more_than_four_references(self):
        with self.assertRaises(ValueError):
            self.provider.generate(
                {"image_prompt": "scene"}, [str(self.ref)] * 5, str(self.root / "out.png")
            )


if __name__ == "__main__":
    unittest.main()
