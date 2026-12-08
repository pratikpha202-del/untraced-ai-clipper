"""Offline contract tests for local ComfyUI character rig visual QC."""
from __future__ import annotations

import unittest

from services.comfyui_character_rig_qc import (
    ComfyUICharacterRigQC,
    LocalCharacterRigQCError,
    _extract_text,
    _parse_report,
    _set_input,
)


class LocalCharacterRigQCTests(unittest.TestCase):
    def test_updates_configured_image_and_prompt_inputs(self):
        workflow = {"1": {"inputs": {"image": "old.png", "text": "old"}}}
        _set_input(workflow, "1", "image", "new.png")
        _set_input(workflow, "1", "text", "inspect this")
        self.assertEqual(workflow["1"]["inputs"], {"image": "new.png", "text": "inspect this"})

    def test_rejects_missing_workflow_input(self):
        with self.assertRaisesRegex(LocalCharacterRigQCError, "no input"):
            _set_input({"1": {"inputs": {"image": "x"}}}, "1", "text", "prompt")

    def test_extracts_text_from_common_comfyui_output_shapes(self):
        entry = {"outputs": {"7": {"text": ['{"status":"pass"}']}}}
        self.assertIn('"status"', _extract_text(entry, "7"))

    def test_parses_json_wrapped_in_markdown_fence(self):
        report = _parse_report("```json\\n{\\\"status\\\":\\\"pass\\\",\\\"confidence\\\":0.9}```")
        self.assertEqual(report["status"], "pass")

    def test_rejects_malformed_model_answer_for_manual_review(self):
        with self.assertRaisesRegex(LocalCharacterRigQCError, "JSON object"):
            _parse_report("I think it looks okay.")

    def test_requires_local_vision_nodes(self):
        with self.assertRaisesRegex(LocalCharacterRigQCError, "image_input and prompt"):
            ComfyUICharacterRigQC(
                server_url="http://127.0.0.1:8188",
                workflow_file="workflow.json",
                input_dir="input",
                node_ids={"image_input": "1"},
                output_node_id="9",
            )


if __name__ == "__main__":
    unittest.main()
