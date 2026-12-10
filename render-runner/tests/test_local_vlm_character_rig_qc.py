import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from services.local_vlm_character_rig_qc import _is_clean_initial_pass


REQUIRED_CHECKS = (
    "identity_match", "face_hair_consistency", "outfit_palette_consistency",
    "anatomy_and_proportions", "joint_alignment", "all_parts_present",
)


class LocalQwenBooleanQcPassTests(unittest.TestCase):
    def test_boolean_true_checks_are_accepted_as_explicit_pass(self):
        report = {
            "status": "pass",
            "confidence": 0.95,
            "checks": {name: True for name in REQUIRED_CHECKS},
            "defects": [],
            "correction_instructions": [],
        }
        self.assertTrue(_is_clean_initial_pass(report, REQUIRED_CHECKS))

    def test_textual_pass_checks_remain_accepted(self):
        report = {
            "status": "pass",
            "confidence": 0.95,
            "checks": {name: "pass" for name in REQUIRED_CHECKS},
            "defects": [],
            "correction_instructions": [],
        }
        self.assertTrue(_is_clean_initial_pass(report, REQUIRED_CHECKS))

    def test_unknown_or_missing_check_never_passes(self):
        checks = {name: True for name in REQUIRED_CHECKS}
        checks["joint_alignment"] = None
        report = {
            "status": "pass",
            "confidence": 0.95,
            "checks": checks,
            "defects": [],
            "correction_instructions": [],
        }
        self.assertFalse(_is_clean_initial_pass(report, REQUIRED_CHECKS))

    def test_defects_or_corrections_still_block_pass(self):
        report = {
            "status": "pass",
            "confidence": 0.95,
            "checks": {name: True for name in REQUIRED_CHECKS},
            "defects": ["visible defect"],
            "correction_instructions": [],
        }
        self.assertFalse(_is_clean_initial_pass(report, REQUIRED_CHECKS))


if __name__ == "__main__":
    unittest.main()
