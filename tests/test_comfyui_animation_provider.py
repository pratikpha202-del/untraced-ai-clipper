"""Tests for the configurable ComfyUI API animation provider."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from services.comfyui_animation_provider import (
    ComfyUIAnimationProvider,
    ComfyUIProviderError,
    _extract_output_file,
    _set_node_input,
)


class ComfyUIProviderTests(unittest.TestCase):
    def test_updates_only_configured_workflow_input(self):
        workflow = {"6": {"class_type": "CLIPTextEncode", "inputs": {"text": "old"}}}
        _set_node_input(workflow, "6", "text", "new prompt")
        self.assertEqual(workflow["6"]["inputs"]["text"], "new prompt")

    def test_rejects_unknown_node_or_input(self):
        with self.assertRaisesRegex(ComfyUIProviderError, "missing"):
            _set_node_input({}, "6", "text", "prompt")
        with self.assertRaisesRegex(ComfyUIProviderError, "no input"):
            _set_node_input({"6": {"inputs": {"clip": ["4", 1]}}}, "6", "text", "prompt")

    def test_extracts_video_helper_suite_output(self):
        entry = {"outputs": {"25": {"gifs": [{
            "filename": "render.mp4", "subfolder": "untraced", "type": "output"
        }]}}}
        self.assertEqual(_extract_output_file(entry, "25"), {
            "filename": "render.mp4", "subfolder": "untraced", "type": "output"
        })

    def test_extracts_alternate_video_output_key(self):
        entry = {"outputs": {"25": {"videos": [{"filename": "render.mp4"}]}}}
        self.assertEqual(_extract_output_file(entry, "25")["filename"], "render.mp4")

    def test_requires_pose_video_before_queueing(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            workflow = root / "workflow_api.json"
            workflow.write_text(json.dumps({
                "6": {"inputs": {"text": "positive"}},
                "7": {"inputs": {"text": "negative"}},
                "12": {"inputs": {"video": "input.mp4"}},
                "25": {"inputs": {"frame_rate": 60}},
            }), encoding="utf-8")
            provider = ComfyUIAnimationProvider(
                server_url="http://127.0.0.1:8188",
                workflow_file=workflow,
                input_dir=root / "comfy-input",
                node_ids={"positive_prompt": "6", "negative_prompt": "7", "pose_video": "12"},
                output_node_id="25",
            )
            with self.assertRaisesRegex(ComfyUIProviderError, "pose_video"):
                provider.generate_from_scene_plan(
                    {"title": "Test", "scenes": []},
                    assets_dir=str(root), scene_backgrounds={}, character_rigs={},
                    output_file=str(root / "out.mp4"), fps=60,
                )

    def test_copies_pose_video_into_comfyui_input_directory(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "pose.mp4"
            source.write_bytes(b"pose-video")
            workflow = root / "workflow.json"
            workflow.write_text("{}", encoding="utf-8")
            provider = ComfyUIAnimationProvider(
                server_url="http://127.0.0.1:8188",
                workflow_file=workflow,
                input_dir=root / "comfy-input",
                node_ids={"positive_prompt": "6", "negative_prompt": "7", "pose_video": "12"},
                output_node_id="25",
            )
            uploaded_name = provider._prepare_pose_video(source)
            self.assertTrue((root / "comfy-input" / uploaded_name).is_file())


if __name__ == "__main__":
    unittest.main()
