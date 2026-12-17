import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from services.char_pratik_rig import (
    REQUIRED_PARTS,
    RigPackError,
    validate_rig_pack,
)


class CharPratikRigValidationTests(unittest.TestCase):
    def _make_pack(self, root: Path):
        assets = [{"id": name, "filename": f"{name}.png"} for name in REQUIRED_PARTS]
        (root / "manifest.json").write_text(
            json.dumps({"character_id": "CHAR_PRATIK", "identity_lock": True, "assets": assets}),
            encoding="utf-8",
        )
        for name in REQUIRED_PARTS:
            image = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
            image.putpixel((32, 32), (180, 120, 90, 255))
            image.save(root / f"{name}.png")

    def test_accepts_complete_transparent_rgba_pack(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._make_pack(root)
            pack = validate_rig_pack(root)
            self.assertEqual(pack.identity, "CHAR_PRATIK")
            self.assertEqual(set(pack.parts), set(REQUIRED_PARTS))

    def test_rejects_missing_part(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._make_pack(root)
            (root / "mouth.png").unlink()
            with self.assertRaisesRegex(RigPackError, "mouth.png"):
                validate_rig_pack(root)

    def test_rejects_flattened_rgb_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._make_pack(root)
            Image.new("RGB", (64, 64), (255, 255, 255)).save(root / "head.png")
            with self.assertRaisesRegex(RigPackError, "RGBA"):
                validate_rig_pack(root)

    def test_rejects_opaque_layer_without_transparency(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._make_pack(root)
            Image.new("RGBA", (64, 64), (255, 255, 255, 255)).save(root / "torso.png")
            with self.assertRaisesRegex(RigPackError, "transparent and visible"):
                validate_rig_pack(root)

    def test_rejects_manifest_with_duplicate_or_missing_parts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._make_pack(root)
            assets = [{"id": name, "filename": f"{name}.png"} for name in REQUIRED_PARTS[:-1]]
            assets.append({"id": "eyes", "filename": "eyes.png"})
            (root / "manifest.json").write_text(
                json.dumps({"character_id": "CHAR_PRATIK", "identity_lock": True, "assets": assets}),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(RigPackError, "16 required parts"):
                validate_rig_pack(root)


if __name__ == "__main__":
    unittest.main()
