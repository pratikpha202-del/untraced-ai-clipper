"""Tests for audio-driven ComfyUI talking-scene staging and workflow wiring."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from services.comfyui_talking_scene_provider import (
    ComfyUITalkingSceneError,
    ComfyUITalkingSceneProvider,
    _extract_media,
    _set_input,
)


class ComfyUITalkingSceneTests(unittest.TestCase):
    def test_sets_configured_workflow_input(self):
        workflow = {"10": {"inputs": {"image": "old.png"}}}
        _set_input(workflow, "10", "image", "new.png")
        self.assertEqual(workflow["10"]["inputs"]["image"], "new.png")

    def test_rejects_missing_workflow_input(self):
        with self.assertRaisesRegex(ComfyUITalkingSceneError, "no input"):
            _set_input({"10": {"inputs": {"image": "x"}}}, "10", "audio", "voice.wav")

    def test_extracts_video_helper_suite_output(self):
        entry = {"outputs": {"25": {"gifs": [{"filename": "talk.mp4"}]}}}
        self.assertEqual(_extract_media(entry, "25")["filename"], "talk.mp4")

    def test_requires_reference_and_audio_node_mapping(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaisesRegex(ComfyUITalkingSceneError, "reference_image"):
                ComfyUITalkingSceneProvider(
                    server_url="http://127.0.0.1:8188",
                    workflow_file=Path(temp) / "wf.json",
                    input_dir=Path(temp) / "input",
                    node_ids={"reference_image": "10"},
                    output_node_id="25",
                )

    def test_stages_image_and_audio_into_comfyui_input(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            image = root / "character.png"
            audio = root / "voice.wav"
            image.write_bytes(b"fake-png")
            audio.write_bytes(b"fake-wav")
            workflow = root / "workflow.json"
            workflow.write_text(json.dumps({
                "10": {"inputs": {"image": "old.png"}},
                "11": {"inputs": {"audio": "old.wav"}},
                "25": {"inputs": {}},
            }), encoding="utf-8")
            provider = ComfyUITalkingSceneProvider(
                server_url="http://127.0.0.1:8188",
                workflow_file=workflow,
                input_dir=root / "comfy-input",
                node_ids={"reference_image": "10", "audio_input": "11"},
                output_node_id="25",
            )
            result_image = provider.node_ids["reference_image"]
            self.assertEqual(result_image, "10")
            from services.comfyui_talking_scene_provider import _stage_input
            staged_image = _stage_input(image, root / "comfy-input", kind="image")
            staged_audio = _stage_input(audio, root / "comfy-input", kind="audio")
            self.assertTrue((root / "comfy-input" / staged_image).is_file())
            self.assertTrue((root / "comfy-input" / staged_audio).is_file())


if __name__ == "__main__":
    unittest.main()
