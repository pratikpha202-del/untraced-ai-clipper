import hashlib
import io
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from untraced_2d_engine.character_reference_generation import generate_character_references_from_bible
from untraced_2d_engine.character_asset_pipeline import CharacterAssetPipelineError


class ReferenceOnlyGenerationTests(unittest.TestCase):
    def setUp(self):
        self.bible = {
            "character_count": 1,
            "visual_style": "premium hand-drawn 2D anime",
            "characters": [{
                "id": "mira", "name": "Mira",
                "face_and_hair": "oval face, long dark hair",
                "fixed_costume": "cream kurta",
                "distinctive_details": "silver hair clip",
            }],
        }

    @staticmethod
    def png(size=32):
        image = Image.new("RGBA", (size, size), (245, 245, 245, 255))
        inset = max(2, size // 5)
        image.paste((30, 80, 150, 255), (inset, inset, size - inset, size - inset))
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        return buffer.getvalue()

    def test_generates_one_reference_and_never_creates_rig_or_manifest(self):
        calls, saved = [], []
        def generator(**kwargs):
            calls.append(kwargs)
            return self.png()
        def checkpoint(character_id, kind, name, path, info):
            saved.append((character_id, kind, name, path.read_bytes(), info))
        with tempfile.TemporaryDirectory() as directory:
            result = generate_character_references_from_bible(
                self.bible, Path(directory), image_generator=generator, on_asset=checkpoint
            )
            self.assertTrue((Path(directory) / "mira" / "character_reference.png").is_file())
        self.assertEqual(len(calls), 1)
        self.assertIsNone(calls[0]["reference_image"])
        self.assertEqual(len(saved), 2)
        self.assertEqual(saved[0][:3], ("mira", "reference", "character_reference"))
        self.assertEqual(saved[1][:3], ("mira", "reference_preview", "character_reference_preview"))
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["generation_calls"], 1)
        self.assertEqual(result["rig_parts_generated"], 0)
        self.assertFalse(result["manifest_generated"])

    def test_resume_restores_verified_drive_reference_without_generation(self):
        data = self.png()
        record = {"drive_file_id": "private-drive-reference", "sha256": hashlib.sha256(data).hexdigest()}
        def fail_generator(**kwargs):
            raise AssertionError("saved reference must not be regenerated")
        with tempfile.TemporaryDirectory() as directory:
            result = generate_character_references_from_bible(
                self.bible, Path(directory), image_generator=fail_generator,
                existing_assets={"mira": {"reference": record}},
                asset_loader=lambda character_id, kind, name: data,
            )
            restored = Path(directory) / "mira" / "character_reference.png"
            self.assertTrue(restored.is_file())
            self.assertEqual(restored.read_bytes(), data)
        self.assertEqual(result["generation_calls"], 0)
        self.assertTrue(result["character_references"][0]["resumed"])

    def test_generated_reference_is_normalized_below_512px_for_scene_inputs(self):
        large_png = self.png(640)
        with tempfile.TemporaryDirectory() as directory:
            result = generate_character_references_from_bible(
                self.bible, Path(directory), image_generator=lambda **kwargs: large_png
            )
        reference = result["character_references"][0]["reference"]
        preview = result["character_references"][0]["reference_preview"]
        self.assertEqual(reference["width"], 640)
        self.assertEqual(reference["height"], 640)
        self.assertEqual(preview["width"], 448)
        self.assertEqual(preview["height"], 448)

    def test_resume_rejects_hash_mismatch(self):
        record = {"drive_file_id": "private-drive-reference", "sha256": "0" * 64}
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(CharacterAssetPipelineError, "SHA-256"):
                generate_character_references_from_bible(
                    self.bible, Path(directory), image_generator=lambda **kwargs: self.png(),
                    existing_assets={"mira": {"reference": record}},
                    asset_loader=lambda *args: self.png(),
                )


if __name__ == "__main__":
    unittest.main()
