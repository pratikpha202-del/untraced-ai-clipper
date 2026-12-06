import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from untraced_2d_engine.universal_story import (
    UniversalAssetError, choose_story_asset, initialize_story_project,
    load_imported_bundle_assets, normalize_story_type, resolve_story_asset_plan,
)


class UniversalStoryAssetsTests(unittest.TestCase):
    def test_story_aliases_normalize(self):
        self.assertEqual(normalize_story_type("Love"), "romantic")
        self.assertEqual(normalize_story_type("Horror/Suspense"), "horror")
        with self.assertRaises(UniversalAssetError):
            normalize_story_type("unknown")

    def test_initialize_layout_is_idempotent_and_non_destructive(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            first = initialize_story_project(root)
            marker = root / "assets" / "props" / "keep.txt"
            marker.write_text("keep")
            second = initialize_story_project(root)
            self.assertEqual(first["story_manifest"], second["story_manifest"])
            self.assertEqual(marker.read_text(), "keep")
            data = json.loads(Path(first["story_manifest"]).read_text())
            self.assertEqual(data["story_type"], "romantic")

    def test_only_approved_intact_bundle_assets_are_loaded(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "assets"
            bundle = root / "bundles" / "test"
            bundle.mkdir(parents=True)
            image = bundle / "background_college.png"
            Image.new("RGBA", (4, 4)).save(image)
            import hashlib
            digest = hashlib.sha256(image.read_bytes()).hexdigest()
            (bundle / "untraced_bundle_manifest.json").write_text(json.dumps({
                "pack_id": "test", "license_status": "approved", "license_id": "CC0-1.0",
                "files": [{"path": image.name, "sha256": digest, "role_candidate": "background_candidate"}]
            }))
            records = load_imported_bundle_assets(root)
            self.assertEqual(len(records), 1)
            selected = choose_story_asset(records, "college")
            self.assertEqual(selected["filename"], image.name)
            image.write_bytes(b"changed")
            with self.assertRaises(UniversalAssetError):
                load_imported_bundle_assets(root)

    def test_quarantined_bundle_is_never_selected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "assets"
            bundle = root / "bundles" / "bad"
            bundle.mkdir(parents=True)
            image = bundle / "haunted_room.png"
            Image.new("RGBA", (4, 4)).save(image)
            (bundle / "untraced_bundle_manifest.json").write_text(json.dumps({
                "pack_id": "bad", "license_status": "quarantine", "license_id": "CUSTOM",
                "files": [{"path": image.name, "sha256": "x", "role_candidate": "background_candidate"}]
            }))
            self.assertEqual(load_imported_bundle_assets(root), [])

    def test_tied_background_matches_require_explicit_choice(self):
        records = [
            {"role_candidate": "background_candidate", "tags": ["college", "campus"], "relative_path": "a.png"},
            {"role_candidate": "background_candidate", "tags": ["college", "campus"], "relative_path": "b.png"},
        ]
        with self.assertRaisesRegex(UniversalAssetError, "ambiguous"):
            choose_story_asset(records, "college")

    def test_explicit_background_and_character_rig_are_resolved(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "assets"
            (root / "backgrounds").mkdir(parents=True)
            (root / "characters" / "hero").mkdir(parents=True)
            Image.new("RGB", (10, 10)).save(root / "backgrounds" / "campus.png")
            (root / "characters" / "hero" / "rig.json").write_text("{}")
            result = resolve_story_asset_plan({
                "story_type": "romantic",
                "scenes": [{"background": "backgrounds/campus.png", "character": "hero", "emotion": "happy"}]
            }, root)
            self.assertTrue(result["scenes"][0]["resolved_character_rig"].endswith("rig.json"))

    def test_parent_traversal_background_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(UniversalAssetError):
                resolve_story_asset_plan({"story_type": "horror", "scenes": [{"background": "../escape.png"}]}, Path(temp))


if __name__ == "__main__":
    unittest.main()
