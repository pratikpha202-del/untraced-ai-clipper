import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from untraced_2d_engine.asset_vault import (
    AssetVaultError, find_assets, validate_asset_pack,
)


class AssetVaultContractTests(unittest.TestCase):
    def _pack(self, root: Path, *, license_id="CC0-1.0", rig=None):
        root.mkdir(parents=True, exist_ok=True)
        evidence = root / "LICENSE.txt"
        evidence.write_text("Commercial use permitted under the stated license.", encoding="utf-8")
        image = root / "head.png"
        image.write_bytes(b"transparent-character-part")
        digest = hashlib.sha256(image.read_bytes()).hexdigest()
        manifest = {
            "schema_version": 1, "pack_id": "anime-character-01",
            "creator": "Asset creator", "source_url": "https://assets.example/pack",
            "license_id": license_id, "license_url": "https://assets.example/license",
            "license_status": "approved", "license_evidence_path": "LICENSE.txt",
            "attribution_required": True, "attribution_text": "Asset creator",
            "files": [{
                "path": "head.png", "sha256": digest, "category": "character_rig",
                "format": "modular_png_json", "runtime_mode": "native_python",
                "tags": ["anime", "female", "horror"], "role_candidate": "character",
            }],
        }
        if rig is not None:
            manifest["character_rig"] = rig
        (root / "untraced_asset_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        return manifest

    def test_accepts_commercially_cleared_pack_and_preserves_provenance(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "pack"
            self._pack(root)
            result = validate_asset_pack(root)
            self.assertEqual(result["license_id"], "CC0-1.0")
            self.assertEqual(result["files"][0]["category"], "character_rig")
            self.assertEqual(result["files"][0]["runtime_mode"], "native_python")
            self.assertTrue(result["attribution_required"])

    def test_rejects_unapproved_or_unknown_license(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "pack"
            self._pack(root, license_id="PERSONAL-USE-ONLY")
            with self.assertRaisesRegex(AssetVaultError, "allow-list"):
                validate_asset_pack(root)

    def test_rejects_tampered_asset_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "pack"
            self._pack(root)
            (root / "head.png").write_bytes(b"changed")
            with self.assertRaisesRegex(AssetVaultError, "hash mismatch"):
                validate_asset_pack(root)

    def test_rejects_path_traversal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "pack"
            manifest = self._pack(root)
            manifest["files"][0]["path"] = "../outside.png"
            (root / "untraced_asset_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(AssetVaultError, "unsafe asset path"):
                validate_asset_pack(root)

    def test_modular_rig_requires_separated_parts_pivots_and_draw_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "pack"
            rig = {"format": "modular_png_json", "runtime_mode": "native_python",
                   "parts": [{"name": "head", "path": "head.png", "pivot": {"x": 0.5, "y": 0.2}, "z_index": 4},
                             {"name": "torso", "path": "head.png", "pivot": {"x": 0.5, "y": 0.5}, "z_index": 2}],
                   "joints": [], "animations": {"idle": []},
                   "mouth_shapes": ["closed", "open"], "blink": {"open": "eyes_open.png", "closed": "eyes_closed.png"}}
            self._pack(root, rig=rig)
            self.assertEqual(validate_asset_pack(root)["character_rig"]["format"], "modular_png_json")

    def test_modular_rig_rejects_missing_pivot(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "pack"
            rig = {"format": "modular_png_json", "runtime_mode": "native_python",
                   "parts": [{"name": "head", "path": "head.png", "z_index": 1},
                             {"name": "torso", "path": "head.png", "pivot": {"x": 0, "y": 0}, "z_index": 0}]}
            self._pack(root, rig=rig)
            with self.assertRaisesRegex(AssetVaultError, "pivot"):
                validate_asset_pack(root)

    def test_ambiguous_equal_asset_matches_fail_closed(self):
        asset = {"category": "background", "tags": ["anime", "school"]}
        packs = [{"pack_id": "one", "license_id": "CC0-1.0", "files": [asset]},
                 {"pack_id": "two", "license_id": "CC0-1.0", "files": [asset]}]
        with self.assertRaisesRegex(AssetVaultError, "ambiguous"):
            find_assets(packs, category="background", tags=["school"])

    def test_no_match_is_empty_not_a_fake_fallback(self):
        self.assertEqual(find_assets([], category="sfx", tags=["footsteps"]), [])


if __name__ == "__main__":
    unittest.main()
