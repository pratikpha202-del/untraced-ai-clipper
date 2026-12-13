import base64
import io
import json as json_module
import sys
import unittest
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "render-runner"))

from character_asset_stage import (
    CharacterAssetStageError,
    generate_character_assets_for_project,
    generate_character_references_for_project,
    recheck_existing_character_rig_for_project,
)
from untraced_2d_engine.character_rig_qc import CharacterRigQCError
from untraced_2d_engine.character_asset_pipeline import REQUIRED_CHARACTER_ASSET_PARTS


class FakeResponse:
    def __init__(self, *, status=200, body=None, content=b"", headers=None):
        self.status_code = status
        self.ok = 200 <= status < 300
        self._body = body or {}
        self.content = content
        self.headers = headers or {}

    def json(self):
        return self._body


class FakeSession:
    def __init__(self, qc_answer=None):
        self.qc_answer = qc_answer
        self.generated = 0
        self.uploaded = {}
        self.checkpoints = {}
        self.calls = []

    @staticmethod
    def png(transparent):
        image = Image.new("RGBA", (48, 48), (245, 245, 245, 255))
        if transparent:
            image = Image.new("RGBA", (48, 48), (0, 0, 0, 0))
            image.paste((35, 90, 160, 255), (8, 8, 40, 40))
        else:
            image.paste((35, 90, 160, 255), (8, 8, 40, 40))
        output = io.BytesIO()
        image.save(output, format="PNG")
        return output.getvalue()

    def post(self, url, *, headers=None, json=None, data=None, files=None, timeout=None):
        self.calls.append((url, data))
        if url.endswith("/internal/character-library/resolve"):
            return FakeResponse(body={"ok": True, "character_assets": {}, "reused_characters": 0, "reused_complete_rigs": 0})
        if url.endswith("/internal/generate-character-asset"):
            self.generated += 1
            reference_mode = "reference_image_base64" in json
            image = self.png(transparent=reference_mode)
            return FakeResponse(body={"image": base64.b64encode(image).decode("ascii")})
        if url.endswith("/internal/inspect-character-rig"):
            checks = {
                "identity_match": "pass", "face_hair_consistency": "pass",
                "outfit_palette_consistency": "pass", "anatomy_and_proportions": "pass",
                "joint_alignment": "pass", "all_parts_present": "pass"
            }
            answer = self.qc_answer or {
                "status": "pass", "confidence": 0.99, "checks": checks,
                "defects": [], "correction_instructions": []
            }
            return FakeResponse(body={
                "answer": json_module.dumps(answer),
                "model": "@cf/moondream/moondream3.1-9B-A2B",
                "provider": "Cloudflare Workers AI Moondream 3.1"
            })
        if url.endswith("/internal/character-asset"):
            stream = files["file"][1]
            content = stream.read()
            kind = data["asset_type"]
            name = data["asset_name"]
            char_id = data["character_id"]
            self.uploaded[(char_id, kind, name)] = content
            record = {
                "drive_file_id": "drive-" + char_id + "-" + kind + "-" + name,
                "sha256": data["sha256"],
                "asset_name": name,
                "mime_type": "application/json" if kind == "manifest" else "image/png",
            }
            checkpoint = self.checkpoints.setdefault(char_id, {"rig_parts": {}})
            if kind == "reference":
                checkpoint["reference"] = record
            elif kind == "reference_preview":
                checkpoint["reference_preview"] = record
            elif kind == "rig_part":
                checkpoint["rig_parts"][name] = record
            else:
                checkpoint["manifest"] = record
            return FakeResponse(body={"ok": True, **record})
        raise AssertionError("Unexpected POST URL: " + url)

    def get(self, url, *, headers=None, params=None, timeout=None):
        self.calls.append((url, params))
        key = (params["character_id"], params["asset_type"], params.get("asset_name") or (
            "character_reference" if params["asset_type"] == "reference" else "character_asset_manifest"
        ))
        content = self.uploaded.get(key)
        if content is None:
            return FakeResponse(status=404, body={"error": "missing"})
        return FakeResponse(content=content)


def approved_project():
    return {
        "project_id": "project_1234567890123456",
        "owner_user_id": "123456789",
        "script": {"status": "approved"},
        "images": {"qc": {"status": "passed"}},
        "production": {
            "character_bible": {
                "character_count": 1,
                "visual_style": "premium hand-drawn 2D anime",
                "characters": [{
                    "id": "mira", "name": "Mira", "age_range": "young adult",
                    "role": "student", "face_and_hair": "oval face, long dark hair",
                    "body_and_posture": "slim build", "fixed_costume": "cream kurta",
                    "distinctive_details": "silver hair clip"
                }]
            },
            "scenes": [{"scene": 1, "drive_file_id": "existing-scene-drive-id", "qc": {"status": "passed"}}]
        }
    }


class CharacterAssetStageTests(unittest.TestCase):
    def test_stage_generates_and_checkpoints_each_character_file_privately(self):
        session = FakeSession()
        result = generate_character_assets_for_project(
            approved_project(), Path(self._tmp_dir()),
            session=session, worker_url="https://worker.example", token="runner-token"
        )
        self.assertEqual(result["character_count"], 1)
        self.assertEqual(result["status"], "ready_for_animation_authoring")
        self.assertEqual(result["generation_calls"], 0)
        self.assertEqual(session.generated, 0)
        self.assertEqual(len(session.uploaded), 18)
        self.assertEqual(len(session.checkpoints["mira"]["rig_parts"]), 16)
        self.assertEqual(result["storage"], "private_google_drive")
        self.assertFalse(result["images_sent_to_telegram"])
        self.assertFalse(result["paid_services_allowed"])

    def test_cpu_rigs_can_be_created_before_any_scene_images_exist(self):
        project = approved_project()
        project["production"]["scenes"] = []
        project.pop("images", None)
        session = FakeSession()
        result = generate_character_assets_for_project(
            project, Path(self._tmp_dir()), session=session,
            worker_url="https://worker.example", token="runner-token"
        )
        self.assertEqual(result["status"], "ready_for_animation_authoring")
        self.assertEqual(result["generation_calls"], 0)
        self.assertEqual(session.generated, 0)
        self.assertEqual(len(session.checkpoints["mira"]["rig_parts"]), 16)
        self.assertFalse(result["existing_scene_images_modified"])

    def test_visual_qc_is_skipped_and_manifest_is_checkpointed(self):
        session = FakeSession(qc_answer={"status": "manual_review", "defects": ["ignored because visual QC is disabled"]})
        result = generate_character_assets_for_project(
            approved_project(), Path(self._tmp_dir()),
            session=session, worker_url="https://worker.example", token="runner-token"
        )
        self.assertEqual(result["status"], "ready_for_animation_authoring")
        self.assertTrue(any(kind == "manifest" for _, kind, _ in session.uploaded))
        self.assertFalse(any(url.endswith("/internal/inspect-character-rig") for url, _ in session.calls))

    def test_stage_resumes_checkpointed_assets_without_regeneration(self):
        session = FakeSession()
        project = approved_project()
        with __import__("tempfile").TemporaryDirectory() as temp:
            first = generate_character_assets_for_project(
                project, Path(temp) / "first", session=session,
                worker_url="https://worker.example", token="runner-token"
            )
            project["production"]["character_assets"] = session.checkpoints
            session.generated = 0
            second = generate_character_assets_for_project(
                project, Path(temp) / "second", session=session,
                worker_url="https://worker.example", token="runner-token"
            )
        self.assertEqual(first["generation_calls"], 0)
        self.assertEqual(second["generation_calls"], 0)
        self.assertEqual(session.generated, 0)
        self.assertEqual(second["character_packs"][0]["resumed_assets"], 17)
        self.assertEqual(second["character_packs"][0]["provider_mode"], "cpu_procedural")

    def test_stage_skips_characters_already_visual_qc_approved_in_drive(self):
        project = approved_project()
        project["production"]["character_assets"] = {
            "mira": {
                "status": "ready",
                "reference": {"drive_file_id": "saved-reference"},
                "rig_parts": {part: {"drive_file_id": "saved-" + part} for part in REQUIRED_CHARACTER_ASSET_PARTS},
                "manifest": {"drive_file_id": "saved-manifest"}
            }
        }
        session = FakeSession()
        result = generate_character_assets_for_project(
            project, Path(self._tmp_dir()), session=session,
            worker_url="https://worker.example", token="runner-token"
        )
        self.assertEqual(result["generation_calls"], 0)
        self.assertEqual(result["reused_existing_assets"], 17)
        self.assertTrue(result["character_packs"][0]["skipped_existing_ready"])
        self.assertEqual(session.calls, [])

    def test_stage_accepts_structurally_saved_scene_images_when_visual_qc_is_deferred(self):
        project = approved_project()
        project["images"]["qc"]["status"] = "deferred"
        project["production"]["scenes"][0]["qc"]["status"] = "deferred"
        session = FakeSession()
        result = generate_character_assets_for_project(
            project, Path(self._tmp_dir()), session=session,
            worker_url="https://worker.example", token="runner-token"
        )
        self.assertEqual(result["status"], "ready_for_animation_authoring")
        self.assertEqual(result["generation_calls"], 0)
        self.assertEqual(len(session.uploaded), 18)

    def test_stage_does_not_wait_for_scene_images_before_cpu_rig_authoring(self):
        project = approved_project()
        project["production"]["scenes"][0]["qc"]["status"] = "pending"
        project["images"]["qc"]["status"] = "in_progress"
        session = FakeSession()
        result = generate_character_assets_for_project(
            project, Path(self._tmp_dir()), session=session,
            worker_url="https://worker.example", token="runner-token"
        )
        self.assertEqual(result["status"], "ready_for_animation_authoring")
        self.assertEqual(result["generation_calls"], 0)
        self.assertEqual(session.generated, 0)
        self.assertEqual(len(session.checkpoints["mira"]["rig_parts"]), 16)

    def test_reference_stage_runs_before_scene_images_and_checkpoints_reference_plus_cpu_rig(self):
        project = approved_project()
        project["production"]["scenes"] = []
        project["images"] = {"qc": {"status": "pending"}}
        session = FakeSession()
        first = generate_character_references_for_project(
            project, Path(self._tmp_dir()), session=session,
            worker_url="https://worker.example", token="runner-token"
        )
        self.assertEqual(first["status"], "references_ready")
        self.assertEqual(first["generation_calls"], 0)
        self.assertEqual(first["rig_parts_generated"], 16)
        self.assertEqual(session.generated, 0)
        self.assertEqual(len(session.uploaded), 18)
        self.assertIn(("mira", "reference", "character_reference"), session.uploaded)
        self.assertNotIn(("mira", "reference_preview", "character_reference_preview"), session.uploaded)
        self.assertEqual(len(session.checkpoints["mira"]["rig_parts"]), 16)

    def test_reference_stage_resumes_private_drive_checkpoint_without_regeneration(self):
        project = approved_project()
        project["production"]["scenes"] = []
        project["images"] = {"qc": {"status": "pending"}}
        session = FakeSession()
        first = generate_character_references_for_project(
            project, Path(self._tmp_dir()), session=session,
            worker_url="https://worker.example", token="runner-token"
        )
        project["production"]["character_assets"] = session.checkpoints
        session.generated = 0
        second = generate_character_references_for_project(
            project, Path(self._tmp_dir()), session=session,
            worker_url="https://worker.example", token="runner-token"
        )
        self.assertEqual(first["generation_calls"], 0)
        self.assertEqual(second["generation_calls"], 0)
        self.assertEqual(session.generated, 0)
        self.assertTrue(second["character_references"][0]["resumed"])


    def test_qc_only_rechecks_existing_drive_assets_without_generation_or_upload(self):
        import hashlib
        import tempfile
        from unittest.mock import patch

        project = approved_project()
        profile = {
            "id": "mira", "character_id": "mira", "identity_lock": True,
            "description": "young student", "face": "oval face", "hair": "long dark hair",
            "outfit": "cream kurta", "palette": "cream and navy",
        }
        project["production"]["character_bible"]["characters"] = [profile]
        session = FakeSession()
        reference = session.png(transparent=False)
        parts = {part: session.png(transparent=True) for part in REQUIRED_CHARACTER_ASSET_PARTS}
        manifest = {
            "schema_version": 2, "character_id": "mira", "identity_lock": True,
            "reference_image": "character_reference.png",
            "assets": [{"id": part, "filename": part + ".png"} for part in REQUIRED_CHARACTER_ASSET_PARTS],
        }
        manifest_bytes = json_module.dumps(manifest).encode("utf-8")
        records = {}
        def add_record(kind, name, content):
            digest = hashlib.sha256(content).hexdigest()
            session.uploaded[("mira", kind, name)] = content
            records[(kind, name)] = {
                "drive_file_id": "private-drive-" + kind + "-" + name,
                "sha256": digest,
            }
        add_record("reference", "character_reference", reference)
        for part, content in parts.items():
            add_record("rig_part", part, content)
        add_record("manifest", "character_asset_manifest", manifest_bytes)
        project["production"]["character_assets"] = {
            "mira": {
                "status": "manual_review",
                "reference": records[("reference", "character_reference")],
                "rig_parts": {part: records[("rig_part", part)] for part in REQUIRED_CHARACTER_ASSET_PARTS},
                "manifest": records[("manifest", "character_asset_manifest")],
            }
        }
        checks = {name: "pass" for name in (
            "identity_match", "face_hair_consistency", "outfit_palette_consistency",
            "anatomy_and_proportions", "joint_alignment", "all_parts_present",
        )}
        def fake_qc(**kwargs):
            return {
                "status": "pass", "confidence": 0.96, "checks": checks,
                "defects": [], "correction_instructions": [],
                "model": "local_qwen2_5_vl_3b",
                "supervisor": "independent_character_visual_qc",
            }
        with tempfile.TemporaryDirectory() as directory:
            with patch("untraced_2d_engine.character_rig_preflight.run_character_rig_structural_preflight", return_value={"status": "passed"}):
                result = recheck_existing_character_rig_for_project(
                    project, "mira", Path(directory), session=session,
                    worker_url="https://worker.example", token="runner-token",
                    qc_supervisor=fake_qc,
                )
        self.assertEqual(result["status"], "passed")
        # A failed structural preflight must veto an otherwise clean visual QC.
        with tempfile.TemporaryDirectory() as directory:
            with patch("untraced_2d_engine.character_rig_preflight.run_character_rig_structural_preflight", return_value={"status": "failed", "errors": ["bad joint map"]}):
                failed_preflight = recheck_existing_character_rig_for_project(
                    project, "mira", Path(directory), session=session,
                    worker_url="https://worker.example", token="runner-token",
                    qc_supervisor=fake_qc,
                )
        self.assertEqual(failed_preflight["status"], "manual_review")
        self.assertTrue(failed_preflight["qc_only"])
        self.assertTrue(result["qc_only"])
        self.assertEqual(result["assets_generated"], 0)
        self.assertEqual(result["assets_uploaded"], 0)
        self.assertEqual(session.generated, 0)
        self.assertEqual(len(session.calls), 36)  # two QC-only reads; no generation or uploads
        self.assertTrue(all(url.endswith("/render-character-asset") for url, _ in session.calls))
        self.assertEqual(project["production"]["character_assets"]["mira"]["status"], "manual_review")

    def _tmp_dir(self):
        import tempfile
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        return directory.name


if __name__ == "__main__":
    unittest.main()
