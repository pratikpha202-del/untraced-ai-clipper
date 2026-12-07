import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from untraced_2d_engine.scene_background_authoring import (
    SceneBackgroundAuthoringError,
    author_scene_background_plates,
)


class SceneBackgroundAuthoringTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.source = self.root / "scene.png"
        image = Image.new("RGB", (96, 96), "#203040")
        ImageDraw.Draw(image).rectangle((30, 12, 65, 88), fill="#d0a080")
        image.save(self.source)
        self.scenes = [{
            "scene": 1,
            "source_image": str(self.source),
            "visual_description": "An abandoned corridor under moonlight",
        }]

    def tearDown(self):
        self.temp.cleanup()

    @staticmethod
    def segmenter(source, scene):
        mask = Image.new("L", source.size, 0)
        ImageDraw.Draw(mask).rectangle((30, 12, 65, 88), fill=255)
        return mask

    @staticmethod
    def inpainter(source, mask, scene):
        output = source.copy()
        ImageDraw.Draw(output).rectangle((30, 12, 65, 88), fill="#203040")
        return output

    @staticmethod
    def qc(source, mask, background, scene):
        return {"status": "pass", "confidence": 0.97, "defects": []}

    def test_creates_separate_qc_passed_background_and_manifest(self):
        result = author_scene_background_plates(
            self.scenes, self.root / "out",
            segment_foreground=self.segmenter,
            inpaint_background=self.inpainter,
            visual_qc=self.qc,
        )
        self.assertEqual(result["scene_count"], 1)
        self.assertEqual(result["qc_passed"], 1)
        plate = self.root / "out" / "scene_0001_background.png"
        self.assertTrue(plate.is_file())
        self.assertFalse(result["slideshow_fallback"])

    def test_resume_reuses_unchanged_qc_passed_checkpoint(self):
        calls = {"segment": 0}
        def segment(source, scene):
            calls["segment"] += 1
            return self.segmenter(source, scene)
        kwargs = {
            "segment_foreground": segment,
            "inpaint_background": self.inpainter,
            "visual_qc": self.qc,
        }
        author_scene_background_plates(self.scenes, self.root / "out", **kwargs)
        author_scene_background_plates(self.scenes, self.root / "out", **kwargs)
        self.assertEqual(calls["segment"], 1)

    def test_rejects_low_confidence_qc(self):
        with self.assertRaisesRegex(SceneBackgroundAuthoringError, "below"):
            author_scene_background_plates(
                self.scenes, self.root / "out",
                segment_foreground=self.segmenter,
                inpaint_background=self.inpainter,
                visual_qc=lambda *args: {"status": "pass", "confidence": 0.5},
            )

    def test_rejects_implausible_mask_without_overwriting_source(self):
        with self.assertRaisesRegex(SceneBackgroundAuthoringError, "coverage"):
            author_scene_background_plates(
                self.scenes, self.root / "out",
                segment_foreground=lambda source, scene: Image.new("L", source.size, 255),
                inpaint_background=self.inpainter,
                visual_qc=self.qc,
            )
        self.assertTrue(self.source.is_file())

    def test_rejects_duplicate_scene_numbers(self):
        with self.assertRaisesRegex(SceneBackgroundAuthoringError, "Duplicate"):
            author_scene_background_plates(
                self.scenes * 2, self.root / "out",
                segment_foreground=self.segmenter,
                inpaint_background=self.inpainter,
                visual_qc=self.qc,
            )


if __name__ == "__main__":
    unittest.main()
