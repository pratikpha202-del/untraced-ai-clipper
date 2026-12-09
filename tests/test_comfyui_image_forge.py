"""Offline contract tests for the quota-independent ComfyUI image forge."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from services.comfyui_image_forge import (
    ComfyUIImageForge,
    LocalImageForgeError,
    _output_image,
    _set_input,
    _bypass_reference_branch,
)


class ComfyUIImageForgeTests(unittest.TestCase):
    def test_updates_only_configured_node_input(self):
        workflow = {"4": {"inputs": {"text": "old", "clip": ["1", 0]}}}
        _set_input(workflow, "4", "text", "new")
        self.assertEqual(workflow["4"]["inputs"]["text"], "new")
        self.assertEqual(workflow["4"]["inputs"]["clip"], ["1", 0])

    def test_rejects_unknown_node_or_input(self):
        with self.assertRaisesRegex(LocalImageForgeError, "missing"):
            _set_input({}, "4", "text", "new")
        with self.assertRaisesRegex(LocalImageForgeError, "no input"):
            _set_input({"4": {"inputs": {"clip": 1}}}, "4", "text", "new")

    def test_prompt_only_reference_bypasses_ipadapter_load_image_branch(self):
        workflow = {
            "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "anime.safetensors"}},
            "5": {"class_type": "IPAdapterUnifiedLoader", "inputs": {"model": ["1", 0], "preset": "PLUS"}},
            "6": {"class_type": "LoadImage", "inputs": {"image": "unused_reference.png"}},
            "7": {"class_type": "IPAdapterAdvanced", "inputs": {
                "model": ["5", 0], "image": ["6", 0], "weight": 0.72
            }},
            "8": {"class_type": "KSampler", "inputs": {"model": ["7", 0]}},
        }
        _bypass_reference_branch(workflow, "6")
        self.assertEqual(workflow["8"]["inputs"]["model"], ["1", 0])

    def test_extracts_only_image_output(self):
        entry = {"outputs": {"9": {"images": [{
            "filename": "character.png", "subfolder": "untraced", "type": "output"
        }]}}}
        self.assertEqual(_output_image(entry, "9")["filename"], "character.png")

    def test_rejects_missing_image_output(self):
        with self.assertRaisesRegex(LocalImageForgeError, "image list"):
            _output_image({"outputs": {"9": {"gifs": []}}}, "9")

    def test_requires_local_workflow_and_mapped_prompt_nodes(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            workflow = root / "workflow.json"
            workflow.write_text("{}", encoding="utf-8")
            with self.assertRaisesRegex(LocalImageForgeError, "positive_prompt"):
                ComfyUIImageForge(
                    server_url="http://127.0.0.1:8188",
                    workflow_file=workflow,
                    input_dir=root / "input",
                    cache_dir=root / "cache",
                    node_ids={"positive_prompt": "1"},
                    output_node_id="9",
                )

    def test_rejects_non_http_server(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            workflow = root / "workflow.json"
            workflow.write_text("{}", encoding="utf-8")
            with self.assertRaisesRegex(LocalImageForgeError, "http"):
                ComfyUIImageForge(
                    server_url="comfyui",
                    workflow_file=workflow,
                    input_dir=root / "input",
                    cache_dir=root / "cache",
                    node_ids={"positive_prompt": "1", "negative_prompt": "2"},
                    output_node_id="9",
                )

    def test_cached_png_reused_without_queueing_comfyui(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            workflow = root / "workflow.json"
            workflow.write_text(json.dumps({
                "1": {"inputs": {"text": "positive"}},
                "2": {"inputs": {"text": "negative"}},
                "9": {"inputs": {}},
            }), encoding="utf-8")
            reference = root / "ref.png"
            reference.write_bytes(b"reference")
            provider = ComfyUIImageForge(
                server_url="http://127.0.0.1:8188",
                workflow_file=workflow,
                input_dir=root / "input",
                cache_dir=root / "cache",
                node_ids={"positive_prompt": "1", "negative_prompt": "2"},
                output_node_id="9",
            )
            # Compute the same content-addressed cache key as the provider.
            import hashlib
            negative = (
                "low quality, low resolution, blurry, malformed anatomy, extra fingers, "
                "missing limbs, inconsistent face, inconsistent costume, text, watermark, "
                "logo, frame, collage, duplicate character"
            )
            ref_hash = hashlib.sha256(reference.read_bytes()).hexdigest()
            workflow_hash = hashlib.sha256(workflow.read_bytes()).hexdigest()
            key = hashlib.sha256(
                ("a detailed anime character\\0" + negative + "\\0" + ref_hash + "\\0" + workflow_hash).encode("utf-8")
            ).hexdigest()
            cache_file = root / "cache" / (key + ".png")
            cache_file.parent.mkdir(parents=True)
            cache_file.write_bytes(bytes((137, 80, 78, 71, 13, 10, 26, 10)) + b"cached-png")
            self.assertEqual(
                provider(prompt="a detailed anime character", reference_image=reference),
                bytes((137, 80, 78, 71, 13, 10, 26, 10)) + b"cached-png",
            )


if __name__ == "__main__":
    unittest.main()
