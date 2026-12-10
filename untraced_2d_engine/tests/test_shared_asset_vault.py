import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from untraced_2d_engine.scene_asset_workflow import plan_scene_assets


class SharedAssetVaultTests(unittest.TestCase):
    def _bundle(self, root: Path, pack_id: str, relative: str, role: str, status: str = "approved"):
        bundle = root / "bundles" / pack_id
        target = bundle / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGBA", (8, 8)).save(target)
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        (bundle / "untraced_bundle_manifest.json").write_text(json.dumps({
            "pack_id": pack_id,
            "license_status": status,
            "license_id": "CC0-1.0",
            "tags": ["anime", "horror"],
            "files": [{"path": relative, "sha256": digest, "role_candidate": role}],
            "animation_clips": {},
        }), encoding="utf-8")
        return target

    def test_shared_vault_background_is_reused_without_flow_generation(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            project_assets = base / "project-assets"
            shared_assets = base / "private-drive" / "UNTRACED_ASSET_VAULT"
            self._bundle(shared_assets, "cinematic-horror", "backgrounds/haunted-room.png", "background_candidate")
            result = plan_scene_assets({
                "story_type": "horror",
                "scenes": [{
                    "description": "A character enters a haunted room",
                    "assets_needed": [{"role": "background", "tags": ["haunted", "room"]}],
                }],
            }, project_assets, shared_assets_root=shared_assets)
            asset = result["resolved_scenes"][0]["assets"][0]["asset"]
            self.assertEqual(result["flow_requests"], [])
            self.assertEqual(asset["library_scope"], "shared")
            self.assertEqual(asset["pack_id"], "cinematic-horror")
            self.assertTrue(Path(asset["path"]).is_file())
            self.assertTrue(result["render_ready"])

    def test_quarantined_shared_pack_is_never_selected(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            shared_assets = base / "shared"
            self._bundle(shared_assets, "unclear-license", "backgrounds/haunted-room.png",
                         "background_candidate", status="quarantine")
            result = plan_scene_assets({
                "scenes": [{
                    "description": "A room",
                    "assets_needed": [{"role": "background", "tags": ["haunted", "room"]}],
                }],
            }, base / "project", shared_assets_root=shared_assets)
            self.assertEqual(result["flow_requests"][0]["provider"], "google_flow")

    def test_shared_asset_hash_mismatch_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            shared_assets = base / "shared"
            target = self._bundle(shared_assets, "tampered", "backgrounds/room.png", "background_candidate")
            target.write_bytes(b"tampered")
            with self.assertRaisesRegex(ValueError, "asset hash mismatch"):
                plan_scene_assets({
                    "scenes": [{
                        "description": "A room",
                        "assets_needed": [{"role": "background", "tags": ["room"]}],
                    }],
                }, base / "project", shared_assets_root=shared_assets)


if __name__ == "__main__":
    unittest.main()
