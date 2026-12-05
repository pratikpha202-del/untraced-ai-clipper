"""Zero-paid ComfyUI adapter regression tests."""
import tempfile
import unittest
from pathlib import Path

from services.comfyui_video_provider import ComfyUIVideoProvider


class ComfyUIProviderTests(unittest.TestCase):
    def test_workflow_replaces_only_exact_untraced_placeholders(self):
        workflow = {
            "1": {"inputs": {"image": "__UNTRACED_IMAGE__"}},
            "2": {"inputs": {"text": "__UNTRACED_PROMPT__"}},
            "3": {"inputs": {"filename_prefix": "__UNTRACED_OUTPUT_PREFIX__"}},
            "4": {"inputs": {"text": "keep this literal"}},
        }
        result = ComfyUIVideoProvider._replace(workflow, {
            "__UNTRACED_IMAGE__": "input.png",
            "__UNTRACED_PROMPT__": "character walks naturally",
            "__UNTRACED_OUTPUT_PREFIX__": "untraced_scene",
        })
        self.assertEqual(result["1"]["inputs"]["image"], "input.png")
        self.assertEqual(result["2"]["inputs"]["text"], "character walks naturally")
        self.assertEqual(result["3"]["inputs"]["filename_prefix"], "untraced_scene")
        self.assertEqual(result["4"]["inputs"]["text"], "keep this literal")

    def test_provider_is_explicitly_zero_paid_and_self_hosted(self):
        with tempfile.TemporaryDirectory() as tmp:
            workflow = Path(tmp) / "workflow.json"
            workflow.write_text("{}", encoding="utf-8")
            provider = ComfyUIVideoProvider("http://127.0.0.1:8188", str(workflow))
            status = provider.availability()
            self.assertFalse(status["paid_services"])
            self.assertTrue(status["requires_user_hosted_comfyui"])
            self.assertTrue(status["requires_installed_open_model"])
            self.assertTrue(status["workflow_exists"])

    def test_rejects_invalid_endpoint_and_missing_workflow(self):
        with self.assertRaises(ValueError):
            ComfyUIVideoProvider("file:///tmp", "/tmp/workflow.json")
        provider = ComfyUIVideoProvider("http://127.0.0.1:8188", "/missing/workflow.json")
        self.assertFalse(provider.availability()["workflow_exists"])


if __name__ == "__main__":
    unittest.main()
