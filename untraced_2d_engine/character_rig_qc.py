"""Independent visual QC Supervisor for the generated 2D character rig pack.

This agent is deliberately separate from the Master Agent. It reviews one private
contact sheet containing the canonical reference, assembled rig preview and all
16 individual parts. Uncertain or malformed model answers fail closed.
"""
from __future__ import annotations

import base64
import io
import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from PIL import Image

from untraced_2d_engine.cloudflare_image_generator import (
    FreeWorkersAIQuotaExceeded,
    WorkersAIGenerationError,
)
from untraced_2d_engine.rig_assembler import build_character_rig_qc_contact_sheet


class CharacterRigQCError(RuntimeError):
    def __init__(self, message: str, report: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.report = report or {"status": "manual_review", "defects": [message]}


class CloudflareCharacterRigQC:
    """Call the private Cloudflare Moondream vision route with a compact QC sheet."""

    MODEL = "@cf/moondream/moondream3.1-9B-A2B"
    MIN_CONFIDENCE = 0.85

    def __init__(
        self,
        *,
        worker_url: str | None = None,
        token: str | None = None,
        project_id: str,
        user_id: str,
        timeout: tuple[int, int] = (20, 120),
        session: Any = None,
    ) -> None:
        self.worker_url = (worker_url or os.environ.get("UNTRACED_WORKER_URL", "")).rstrip("/")
        self.token = token or os.environ.get("RENDER_RUNNER_TOKEN", "")
        self.project_id = str(project_id).strip()
        self.user_id = str(user_id).strip()
        self.timeout = timeout
        self.session = session
        if not self.worker_url or not self.token:
            raise WorkersAIGenerationError("Private visual QC Worker URL/token is not configured.")
        if not self.project_id or not self.user_id:
            raise WorkersAIGenerationError("Project and owner IDs are required for private visual QC.")

    @staticmethod
    def _prepare_sheet(path: str | Path) -> bytes:
        source_path = Path(path)
        if not source_path.is_file():
            raise CharacterRigQCError("Character rig QC contact sheet is missing.")
        try:
            with Image.open(source_path) as source:
                image = source.convert("RGB")
                image.thumbnail((768, 768), Image.Resampling.LANCZOS)
                buffer = io.BytesIO()
                image.save(buffer, format="JPEG", quality=88, optimize=True)
                data = buffer.getvalue()
        except Exception as exc:
            raise CharacterRigQCError(f"Character rig QC contact sheet could not be encoded: {exc}") from exc
        if not data or len(data) > 1_400_000:
            raise CharacterRigQCError("Character rig QC contact sheet exceeds the safe private request size.")
        return data

    @staticmethod
    def _parse_answer(answer: str) -> dict[str, Any]:
        text = str(answer or "").strip()
        text = re.sub(r"^\s*```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```\s*$", "", text)
        try:
            result = json.loads(text)
        except Exception as exc:
            raise CharacterRigQCError(
                "Visual QC model returned malformed JSON; manual review is required.",
                {"status": "manual_review", "defects": ["malformed_model_response"], "raw_answer": text[:1200]},
            ) from exc
        if not isinstance(result, dict):
            raise CharacterRigQCError("Visual QC model response must be a JSON object.")
        return result

    def __call__(
        self,
        *,
        profile: dict[str, Any],
        reference_path: str | Path,
        asset_root: str | Path,
        rig_layout: dict[str, Any],
        _attempt: int = 1,
    ) -> dict[str, Any]:
        character_id = str(profile.get("character_id") or profile.get("id") or "")
        sheet_path = build_character_rig_qc_contact_sheet(
            character_id,
            reference_path,
            asset_root,
            rig_layout,
            Path(asset_root) / "character_rig_qc_contact_sheet.png",
        )
        image_bytes = self._prepare_sheet(sheet_path)
        payload = {
            "project_id": self.project_id,
            "user_id": self.user_id,
            "character_id": character_id,
            "contact_sheet_base64": base64.b64encode(image_bytes).decode("ascii"),
            "mime_type": "image/jpeg",
        }
        request_url = self.worker_url + "/internal/inspect-character-rig"
        headers = {"Authorization": "Bearer " + self.token, "Content-Type": "application/json"}
        status_code = 0
        try:
            if self.session is not None:
                response = self.session.post(request_url, headers=headers, json=payload, timeout=self.timeout)
                status_code = int(response.status_code)
                body = response.json()
            else:
                request = urllib.request.Request(
                    request_url, data=json.dumps(payload).encode("utf-8"),
                    headers=headers, method="POST"
                )
                try:
                    with urllib.request.urlopen(request, timeout=max(self.timeout)) as response:
                        status_code = int(response.status)
                        body = json.loads(response.read().decode("utf-8"))
                except urllib.error.HTTPError as response:
                    status_code = int(response.code)
                    body = json.loads(response.read().decode("utf-8") or "{}")
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise WorkersAIGenerationError(f"Private character visual QC request failed: {exc}") from exc
        except Exception as exc:
            raise CharacterRigQCError("Private character visual QC returned a non-JSON response.") from exc
        if status_code == 429 and body.get("error") == "workers_ai_daily_neuron_limit":
            raise FreeWorkersAIQuotaExceeded(
                "Cloudflare Workers AI daily free Neuron allocation exhausted during character visual QC. "
                "Pause and retry after the provider reset; no paid fallback.",
                quota=body.get("quota") or {},
                provider=body.get("provider") or self.MODEL,
            )
        # Empty model answers and transient 5xx responses are provider glitches,
        # not visual defects. Retry the QC request immediately (no long polling or
        # cooldown); the image itself remains checkpointed and is not regenerated.
        transient_qc_failure = (
            status_code >= 500
            or (status_code == 429 and body.get("error") == "empty_character_qc_answer")
        )
        if transient_qc_failure and _attempt < 3:
            return self(
                profile=profile,
                reference_path=reference_path,
                asset_root=asset_root,
                rig_layout=rig_layout,
                _attempt=_attempt + 1,
            )
        if not 200 <= status_code < 300:
            raise WorkersAIGenerationError(
                "Private character visual QC service returned HTTP "
                + str(status_code) + ": " + str(body.get("error") or "provider_unavailable")
            )
        if not isinstance(body.get("answer"), str) or not body["answer"].strip():
            if _attempt < 3:
                return self(
                    profile=profile,
                    reference_path=reference_path,
                    asset_root=asset_root,
                    rig_layout=rig_layout,
                    _attempt=_attempt + 1,
                )
            raise CharacterRigQCError(
                "Private character visual QC returned an empty answer; manual review is required.",
                {"status": "manual_review", "defects": ["empty_model_answer"]},
            )

        report = self._parse_answer(body["answer"])
        checks = report.get("checks") if isinstance(report.get("checks"), dict) else {}
        required_checks = (
            "identity_match", "face_hair_consistency", "outfit_palette_consistency",
            "anatomy_and_proportions", "joint_alignment", "all_parts_present",
        )
        confidence = report.get("confidence", 0)
        try:
            confidence = float(confidence)
        except (TypeError, ValueError):
            confidence = 0.0
        passed = (
            report.get("status") == "pass"
            and confidence >= self.MIN_CONFIDENCE
            and all(checks.get(name) == "pass" for name in required_checks)
            and isinstance(report.get("defects"), list) and len(report["defects"]) == 0
            and isinstance(report.get("correction_instructions"), list) and len(report["correction_instructions"]) == 0
        )
        normalized = {
            **report,
            "status": "pass" if passed else "manual_review",
            "confidence": confidence,
            "model": self.MODEL,
            "supervisor": "independent_character_visual_qc",
            "required_checks": list(required_checks),
            "raw_answer": body["answer"][:4000],
        }
        if not passed:
            raise CharacterRigQCError(
                "Independent visual QC did not confidently approve the character rig; assets are checkpointed for review.",
                normalized,
            )
        return normalized
