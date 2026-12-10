"""GPU-local Qwen2.5-VL supervisor for strict character rig visual QC.

The model is loaded lazily once per worker process, quantized to 4-bit on CUDA,
and never calls a hosted vision API. Any missing/uncertain check fails closed.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from PIL import Image

from untraced_2d_engine.character_rig_qc import CharacterRigQCError
from untraced_2d_engine.rig_assembler import build_character_rig_qc_contact_sheet
from untraced_2d_engine.character_asset_pipeline import REQUIRED_CHARACTER_ASSET_PARTS


def _has_safe_part_corrections(value: Any) -> bool:
    """Return true only when QC supplied an actionable instruction for an exact rig part."""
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
    """Normalize strict boolean or textual QC check results without treating unknowns as passes."""
    if value is True or (isinstance(value, str) and value.strip().lower() == "pass"):
        return "pass"
    if value is False or (isinstance(value, str) and value.strip().lower() == "fail"):
        return "fail"
    return "fail"

def _is_clean_initial_pass(report: dict[str, Any], required_checks: tuple[str, ...]) -> bool:
    """Accept explicit pass reports with either boolean or textual check values."""
    raw_checks = report.get("checks") if isinstance(report.get("checks"), dict) else {}
    corrections = report.get("correction_instructions")
    defects = report.get("defects")
    return (
        report.get("status") == "pass"
        and all(_normalize_check_value(raw_checks.get(name)) == "pass" for name in required_checks)
        and isinstance(defects, list) and not defects
        and isinstance(corrections, list) and not corrections
    )


class LocalVisionQcError(CharacterRigQCError):
    """Local GPU vision QC could not produce a trustworthy report."""


class QwenCharacterRigQC:
    MODEL_ID = "Qwen/Qwen2.5-VL-3B-Instruct"
    MODEL_TAG = "local_qwen2_5_vl_3b"
    REQUIRED_CHECKS = (
        "identity_match", "face_hair_consistency", "outfit_palette_consistency",
        "anatomy_and_proportions", "joint_alignment", "all_parts_present",
    )
    _model = None
    _processor = None

    @classmethod
    def _load(cls):
        if cls._model is not None and cls._processor is not None:
            return cls._model, cls._processor
        import torch
        from transformers import AutoProcessor, BitsAndBytesConfig, Qwen2_5_VLForConditionalGeneration

        if not torch.cuda.is_available():
            raise LocalVisionQcError("Local character visual QC requires an available CUDA GPU.")
        model_id = os.environ.get("UNTRACED_LOCAL_VLM_MODEL", cls.MODEL_ID).strip() or cls.MODEL_ID
        quantization = BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_quant_type="nf4",
            bnb_4bit_compute_dtype=torch.float16,
            bnb_4bit_use_double_quant=True,
        )
        cls._processor = AutoProcessor.from_pretrained(model_id)
        cls._model = Qwen2_5_VLForConditionalGeneration.from_pretrained(
            model_id,
            quantization_config=quantization,
            device_map="auto",
            torch_dtype=torch.float16,
            low_cpu_mem_usage=True,
        )
        cls.MODEL_ID = model_id
        return cls._model, cls._processor

    def __call__(
        self,
        *,
        profile: dict[str, Any],
        reference_path: str | Path,
        asset_root: str | Path,
        rig_layout: dict[str, Any],
    ) -> dict[str, Any]:
        character_id = str(profile.get("character_id") or profile.get("id") or "")
        sheet_path = build_character_rig_qc_contact_sheet(
            character_id, reference_path, asset_root, rig_layout,
            Path(asset_root) / "local_character_rig_qc_contact_sheet.png",
        )
        instructions = {
            "task": "independent_visual_quality_control",
            "character_id": character_id,
            "character_identity": {
                key: profile.get(key) for key in (
                    "description", "face", "hair", "skin_description", "outfit",
                    "palette", "identity_anchors", "negative_constraints",
                ) if profile.get(key) is not None
            },
            "review_panels": {
                "top_left": "canonical approved reference",
                "top_right": "assembled rig preview",
                "bottom": "all 16 separated transparent rig parts with labels",
            },
            "required_checks": list(self.REQUIRED_CHECKS),
            "check_definitions": {
                "identity_match": "assembled rig and all parts preserve canonical identity",
                "face_hair_consistency": "face shape, eyes, hairline, hairstyle and hair color match",
                "outfit_palette_consistency": "garment design, colors and accessories match",
                "anatomy_and_proportions": "body parts are plausible, complete and proportionate",
                "joint_alignment": "shoulder, elbow, wrist, hip, knee and ankle joins align",
                "all_parts_present": "all 16 labeled parts are present and visually usable",
            },
            "response_schema": {
                "status": "pass or fail",
                "confidence": "number from 0 to 1",
                "checks": {name: "pass or fail" for name in self.REQUIRED_CHECKS},
                "defects": ["specific visible defect strings"],
                "correction_instructions": [{"part": "exact part id", "instruction": "targeted repair"}],
            },
            "rules": [
                "Inspect only the supplied image; do not infer unseen details.",
                "Fail uncertain checks. Never return pass with a defect or correction.",
                "Return one JSON object only. Confidence must reflect visible evidence.",
                "Use exact part IDs visible in the contact sheet for corrections.",
            ],
        }
        model, processor = self._load()
        try:
            image = Image.open(sheet_path).convert("RGB")
            messages = [{
                "role": "user",
                "content": [
                    {"type": "image", "image": image},
                    {"type": "text", "text": json.dumps(instructions, ensure_ascii=False)},
                ],
            }]
            prompt = processor.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
            inputs = processor(text=[prompt], images=[image], padding=True, return_tensors="pt")
            inputs = inputs.to(model.device)
            generated = model.generate(**inputs, max_new_tokens=700, do_sample=False)
            new_tokens = generated[:, inputs.input_ids.shape[1]:]
            answer = processor.batch_decode(new_tokens, skip_special_tokens=True)[0].strip()
        except Exception as exc:
            raise LocalVisionQcError(
                "Local Qwen GPU visual QC inference failed: " + str(exc)[:300],
                {"status": "manual_review", "defects": ["local_vlm_inference_error"]},
            ) from exc
        finally:
            try:
                image.close()
            except Exception:
                pass

        source = answer.replace("```json", "").replace("```", "").strip()
        first, last = source.find("{"), source.rfind("}")
        if first < 0 or last <= first:
            raise LocalVisionQcError(
                "Local Qwen GPU visual QC returned no JSON report.",
                {"status": "manual_review", "defects": ["malformed_model_response"], "raw_answer": source[:1000]},
            )
        try:
            report = json.loads(source[first:last + 1])
        except json.JSONDecodeError as exc:
            raise LocalVisionQcError(
                "Local Qwen GPU visual QC returned malformed JSON.",
                {"status": "manual_review", "defects": ["malformed_model_response"], "raw_answer": source[:1000]},
            ) from exc
        # Qwen can report a failed check but omit the required repair list.
        # Ask once more for exact, visually supported part-level corrections.
        # This does not weaken QC: unlocalizable defects remain hard failures.
        corrections_first = report.get("correction_instructions")
        first_pass = _is_clean_initial_pass(report, self.REQUIRED_CHECKS)
        correction_retry_used = False
        if not first_pass and not _has_safe_part_corrections(corrections_first):
            correction_retry_used = True
            retry_instructions = {
                "task": "second_pass_part_specific_visual_qc_correction_mapping",
                "character_id": character_id,
                "previous_qc_report": report,
                "allowed_exact_part_ids": list(REQUIRED_CHARACTER_ASSET_PARTS),
                "required_checks": list(self.REQUIRED_CHECKS),
                "instructions": [
                    "Reinspect the same supplied contact sheet carefully.",
                    "For every failed check or visible defect, identify the exact affected part using allowed_exact_part_ids.",
                    "Return correction_instructions as objects with exact keys part and instruction when a visible defect maps safely to a part.",
                    "Do not use whole_pack, unknown IDs, or generic review instructions.",
                    "If the defect cannot be localized from visible evidence, return an empty correction list and status fail; never guess.",
                    "Do not change a failed check to pass unless the image visibly supports that decision.",
                    "Return one JSON object only, matching the response schema.",
                ],
                "response_schema": {
                    "status": "pass or fail",
                    "confidence": "number from 0 to 1",
                    "checks": {name: "pass or fail" for name in self.REQUIRED_CHECKS},
                    "defects": ["specific visible defect strings"],
                    "correction_instructions": [{"part": "exact allowed part id", "instruction": "specific visual repair"}],
                },
            }
            try:
                with Image.open(sheet_path) as retry_source:
                    retry_image = retry_source.convert("RGB")
                retry_messages = [{
                    "role": "user",
                    "content": [
                        {"type": "image", "image": retry_image},
                        {"type": "text", "text": json.dumps(retry_instructions, ensure_ascii=False)},
                    ],
                }]
                retry_prompt = processor.apply_chat_template(
                    retry_messages, tokenize=False, add_generation_prompt=True
                )
                retry_inputs = processor(
                    text=[retry_prompt], images=[retry_image], padding=True, return_tensors="pt"
                ).to(model.device)
                retry_generated = model.generate(**retry_inputs, max_new_tokens=700, do_sample=False)
                retry_tokens = retry_generated[:, retry_inputs.input_ids.shape[1]:]
                retry_answer = processor.batch_decode(retry_tokens, skip_special_tokens=True)[0].strip()
                retry_image.close()
                retry_source_text = retry_answer.replace("```json", "").replace("```", "").strip()
                retry_first, retry_last = retry_source_text.find("{"), retry_source_text.rfind("}")
                if retry_first >= 0 and retry_last > retry_first:
                    retry_report = json.loads(retry_source_text[retry_first:retry_last + 1])
                    if isinstance(retry_report, dict):
                        report = retry_report
                        answer = retry_answer
            except Exception:
                # Preserve the original failed report; never convert retry errors to a pass.
                pass

        raw_checks = report.get("checks") if isinstance(report.get("checks"), dict) else {}
        checks = {name: _normalize_check_value(raw_checks.get(name)) for name in self.REQUIRED_CHECKS}
        try:
            confidence = float(report.get("confidence", 0))
        except (TypeError, ValueError):
            confidence = 0.0
        defects = report.get("defects")
        corrections = report.get("correction_instructions")
        passed = (
            report.get("status") == "pass"
            and confidence >= 0.85
            and all(checks.get(name) == "pass" for name in self.REQUIRED_CHECKS)
            and isinstance(defects, list) and not defects
            and isinstance(corrections, list) and not corrections
        )
        return {
            **report,
            "status": "pass" if passed else "fail",
            "confidence": confidence,
            "checks": checks,
            "defects": defects if isinstance(defects, list) else ["invalid_defects_list"],
            "correction_instructions": corrections if isinstance(corrections, list) else [],
            "model": self.MODEL_TAG,
            "model_id": self.MODEL_ID,
            "supervisor": "independent_character_visual_qc",
            "correction_retry_used": correction_retry_used,
            "raw_answer": answer[:2000],
        }
