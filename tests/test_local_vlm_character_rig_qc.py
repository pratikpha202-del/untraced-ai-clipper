"""Regression tests for safe part-specific Qwen QC correction detection."""
from __future__ import annotations

import unittest

from services.local_vlm_character_rig_qc import _has_safe_part_corrections


class QwenCorrectionValidationTests(unittest.TestCase):
    def test_rejects_nonempty_but_unstructured_string_list(self):
        self.assertFalse(_has_safe_part_corrections(["Regenerate the left hand"]))

    def test_rejects_unknown_part_even_with_instruction(self):
        self.assertFalse(_has_safe_part_corrections([
            {"part": "whole_pack", "instruction": "Review everything"}
        ]))

    def test_rejects_empty_instruction(self):
        self.assertFalse(_has_safe_part_corrections([
            {"part": "left_hand", "instruction": "  "}
        ]))

    def test_accepts_exact_part_with_actionable_instruction(self):
        self.assertTrue(_has_safe_part_corrections([
            {"part": "left_hand", "instruction": "Match the canonical sleeve edge."}
        ]))

    def test_rejects_mixed_valid_and_invalid_corrections(self):
        self.assertFalse(_has_safe_part_corrections([
            {"part": "left_hand", "instruction": "Match the canonical sleeve edge."},
            {"part": "whole_pack", "instruction": "Review everything"},
        ]))

    def test_rejects_non_list(self):
        self.assertFalse(_has_safe_part_corrections({"left_hand": "fix sleeve"}))


if __name__ == "__main__":
    unittest.main()
