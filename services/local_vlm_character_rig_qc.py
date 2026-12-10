"""Compatibility helpers for character-rig QC.

The former local Qwen/CUDA implementation has been retired. Production visual QC
is performed by the authenticated Cloudflare Image Worker; this module contains
only strict report-normalization helpers for older tests and integrations.
"""
from __future__ import annotations

from typing import Any

from untraced_2d_engine.character_rig_qc import CharacterRigQCError
from untraced_2d_engine.character_asset_pipeline import REQUIRED_CHARACTER_ASSET_PARTS


def _has_safe_part_corrections(value: Any) -> bool:
    if not isinstance(value, list):
        return False
    allowed = set(REQUIRED_CHARACTER_ASSET_PARTS)
    return bool(value) and all(
        isinstance(item, dict)
        and str(item.get("part") or "").strip() in allowed
        and bool(str(item.get("instruction") or "").strip())
        for item in value
    )


def _normalize_check_value(value: Any) -> str:
    if value is True or (isinstance(value, str) and value.strip().lower() == "pass"):
        return "pass"
    return "fail"


def _is_clean_initial_pass(report: dict[str, Any], required_checks: tuple[str, ...]) -> bool:
    raw_checks = report.get("checks") if isinstance(report.get("checks"), dict) else {}
    return (
        report.get("status") == "pass"
        and all(_normalize_check_value(raw_checks.get(name)) == "pass" for name in required_checks)
        and isinstance(report.get("defects"), list) and not report["defects"]
        and isinstance(report.get("correction_instructions"), list)
        and not report["correction_instructions"]
    )


class LocalVisionQcError(CharacterRigQCError):
    """Raised when a retired local vision-QC backend is requested."""


class QwenCharacterRigQC:
    """Retired compatibility stub; use CloudflareCharacterRigQC in production."""

    REQUIRED_CHECKS = (
        "identity_match", "face_hair_consistency", "outfit_palette_consistency",
        "anatomy_and_proportions", "joint_alignment", "all_parts_present",
    )

    def __call__(self, **kwargs: Any) -> dict[str, Any]:
        raise LocalVisionQcError(
            "Local GPU vision QC has been retired. Use the authenticated CPU-runner-to-Cloudflare QC bridge."
        )
