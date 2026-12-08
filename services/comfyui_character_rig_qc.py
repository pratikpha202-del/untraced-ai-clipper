"""Local vision-model QC for character rigs through a self-hosted ComfyUI workflow.

The workflow must load the supplied contact sheet, inspect it against the supplied
JSON QC instructions, and expose its text response on a configured output node.
No hosted vision API or daily provider quota is used.
"""
from __future__ import annotations

import json
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

from untraced_2d_engine.character_rig_qc import CharacterRigQCError
from untraced_2d_engine.rig_assembler import build_character_rig_qc_contact_sheet


class LocalCharacterRigQCError(CharacterRigQCError):
    """Local vision QC could not return a trustworthy review."""


def _set_input(workflow: dict[str, Any], node_id: str, input_name: str, value: Any) -> None:
    node = workflow.get(str(node_id))
    if not isinstance(node, dict) or not isinstance(node.get("inputs"), dict):
        raise LocalCharacterRigQCError(f"QC workflow node {node_id!r} or inputs are missing")
    if input_name not in node["inputs"]:
        raise LocalCharacterRigQCError(f"QC workflow node {node_id!r} has no input {input_name!r}")
    node["inputs"][input_name] = value


def _extract_text(entry: dict[str, Any], node_id: str) -> str:
    outputs = entry.get("outputs")
    node = outputs.get(str(node_id)) if isinstance(outputs, dict) else None
    if not isinstance(node, dict):
        raise LocalCharacterRigQCError(f"QC output node {node_id!r} is missing")
    values: list[str] = []
    for key in ("text", "string", "answer", "caption"):
        value = node.get(key)
        if isinstance(value, str) and value.strip():
            values.append(value.strip())
        elif isinstance(value, list):
            values.extend(str(item).strip() for item in value if isinstance(item, str) and item.strip())
    ui = node.get("ui")
    if isinstance(ui, dict):
        for key in ("text", "string"):
            value = ui.get(key)
            if isinstance(value, str) and value.strip():
                values.append(value.strip())
            elif isinstance(value, list):
                values.extend(str(item).strip() for item in value if isinstance(item, str) and item.strip())
    if not values:
        raise LocalCharacterRigQCError("Local vision QC returned no text from its output node")
    return "\n".join(values)


def _parse_report(answer: str) -> dict[str, Any]:
    source = str(answer or "").strip()
    source = source.replace("```json", "").replace("```", "").strip()
    first, last = source.find("{"), source.rfind("}")
    if first < 0 or last <= first:
        raise LocalCharacterRigQCError(
            "Local vision QC response did not contain a JSON object.",
            {"status": "manual_review", "defects": ["malformed_model_response"], "raw_answer": source[:1200]},
        )
    try:
        report = json.loads(source[first:last + 1])
    except json.JSONDecodeError as exc:
        raise LocalCharacterRigQCError(
            "Local vision QC returned malformed JSON.",
            {"status": "manual_review", "defects": ["malformed_model_response"], "raw_answer": source[:1200]},
        ) from exc
    if not isinstance(report, dict):
        raise LocalCharacterRigQCError("Local vision QC response must be a JSON object.")
    return report


class ComfyUICharacterRigQC:
    """Run independent character identity/anatomy review using a local vision model."""

    REQUIRED_CHECKS = (
        "identity_match", "face_hair_consistency", "outfit_palette_consistency",
        "anatomy_and_proportions", "joint_alignment", "all_parts_present",
    )

    def __init__(
        self,
        *,
        server_url: str,
        workflow_file: str | Path,
        input_dir: str | Path,
        node_ids: dict[str, str],
        output_node_id: str,
        image_input: str = "image",
        prompt_input: str = "text",
        timeout_seconds: int = 900,
        poll_interval_seconds: float = 2.0,
    ) -> None:
        self.server_url = str(server_url).rstrip("/")
        if not self.server_url.startswith(("http://", "https://")):
            raise LocalCharacterRigQCError("QC server_url must use http:// or https://")
        self.workflow_file = Path(workflow_file).expanduser().resolve()
        self.input_dir = Path(input_dir).expanduser().resolve()
        self.node_ids = dict(node_ids)
        if not {"image_input", "prompt"}.issubset(self.node_ids):
            raise LocalCharacterRigQCError("QC node_ids must map image_input and prompt")
        self.output_node_id = str(output_node_id)
        if not self.output_node_id:
            raise LocalCharacterRigQCError("QC output_node_id is required")
        if isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, int) or timeout_seconds < 1:
            raise LocalCharacterRigQCError("QC timeout_seconds must be positive")
        if poll_interval_seconds <= 0:
            raise LocalCharacterRigQCError("QC poll_interval_seconds must be positive")
        self.image_input = image_input
        self.prompt_input = prompt_input
        self.timeout_seconds = timeout_seconds
        self.poll_interval_seconds = float(poll_interval_seconds)

    def _request(self, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            self.server_url + path,
            data=data,
            headers={"Content-Type": "application/json"} if data is not None else {},
            method="POST" if data is not None else "GET",
        )
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                result = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise LocalCharacterRigQCError(f"Local ComfyUI QC request failed at {path}: {exc}") from exc
        if not isinstance(result, dict):
            raise LocalCharacterRigQCError("Local ComfyUI QC returned invalid JSON")
        return result

    def _wait(self, prompt_id: str) -> dict[str, Any]:
        deadline = time.monotonic() + self.timeout_seconds
        while time.monotonic() < deadline:
            history = self._request("/history/" + urllib.parse.quote(prompt_id))
            entry = history.get(prompt_id)
            if isinstance(entry, dict):
                status = entry.get("status") or {}
                state = str(status.get("status_str", "")).lower() if isinstance(status, dict) else ""
                if state in {"error", "failed"}:
                    raise LocalCharacterRigQCError("Local vision QC workflow failed: " + str(status.get("messages", [])))
                if isinstance(entry.get("outputs"), dict) and entry["outputs"]:
                    return entry
            time.sleep(self.poll_interval_seconds)
        raise LocalCharacterRigQCError(f"Local vision QC job {prompt_id} timed out")

    def __call__(
        self,
        *,
        profile: dict[str, Any],
        reference_path: str | Path,
        asset_root: str | Path,
        rig_layout: dict[str, Any],
    ) -> dict[str, Any]:
        try:
            workflow = json.loads(self.workflow_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise LocalCharacterRigQCError(f"Cannot read local QC API workflow: {exc}") from exc
        if not isinstance(workflow, dict) or not workflow:
            raise LocalCharacterRigQCError("Local QC API workflow must be a non-empty object")

        character_id = str(profile.get("character_id") or profile.get("id") or "")
        sheet = build_character_rig_qc_contact_sheet(
            character_id, reference_path, asset_root, rig_layout,
            Path(asset_root) / "local_character_rig_qc_contact_sheet.png",
        )
        self.input_dir.mkdir(parents=True, exist_ok=True)
        staged_name = "untraced_rig_qc_" + uuid.uuid4().hex + ".png"
        shutil.copy2(sheet, self.input_dir / staged_name)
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
                "identity_match": "assembled rig and all parts preserve the canonical reference identity",
                "face_hair_consistency": "face shape, eyes, hairline, hairstyle and hair color match",
                "outfit_palette_consistency": "garment design, colors and accessories match",
                "anatomy_and_proportions": "body parts are plausible, complete and proportionate",
                "joint_alignment": "parts have compatible shoulder, elbow, wrist, hip, knee and ankle joins",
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
                "Inspect the supplied image; do not infer unseen details.",
                "Fail uncertain checks. Never return pass with a defect or correction.",
                "Return JSON only. Confidence must reflect visual evidence.",
                "Use only the exact 16 part IDs visible in the contact sheet for corrections.",
            ],
        }
        _set_input(workflow, self.node_ids["image_input"], self.image_input, staged_name)
        _set_input(
            workflow, self.node_ids["prompt"], self.prompt_input,
            json.dumps(instructions, ensure_ascii=False),
        )
        queued = self._request("/prompt", {"prompt": workflow, "client_id": "untraced-rig-qc-" + uuid.uuid4().hex})
        prompt_id = queued.get("prompt_id")
        if not prompt_id:
            raise LocalCharacterRigQCError("Local QC server did not return prompt_id: " + str(queued))
        entry = self._wait(str(prompt_id))
        report = _parse_report(_extract_text(entry, self.output_node_id))
        checks = report.get("checks") if isinstance(report.get("checks"), dict) else {}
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
            "checks": {name: checks.get(name, "fail") for name in self.REQUIRED_CHECKS},
            "defects": defects if isinstance(defects, list) else ["invalid_defects_list"],
            "correction_instructions": corrections if isinstance(corrections, list) else [],
            "model": "local_comfyui_vlm",
            "supervisor": "independent_character_visual_qc",
        }
