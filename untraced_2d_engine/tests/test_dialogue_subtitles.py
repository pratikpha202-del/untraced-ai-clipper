import unittest
from PIL import Image, ImageChops

from untraced_2d_engine.engine import _draw_dialogue_subtitle


class DialogueSubtitleTests(unittest.TestCase):
    def test_subtitle_adds_speaker_and_dialogue_to_frame(self):
        frame = Image.new("RGBA", (720, 1280), (20, 30, 40, 255))
        result = _draw_dialogue_subtitle(frame, {
            "subtitle": True,
            "speaker": "Meera",
            "dialogue": "Can we talk for a minute?",
        })
        self.assertNotEqual(ImageChops.difference(frame.convert("RGB"), result.convert("RGB")).getbbox(), None)

    def test_disabled_or_empty_subtitle_leaves_frame_unchanged(self):
        frame = Image.new("RGBA", (720, 1280), (20, 30, 40, 255))
        disabled = _draw_dialogue_subtitle(frame, {
            "subtitle": False, "speaker": "Meera", "dialogue": "Hello",
        })
        empty = _draw_dialogue_subtitle(frame, {
            "subtitle": True, "speaker": "Meera", "dialogue": "",
        })
        self.assertEqual(ImageChops.difference(frame.convert("RGB"), disabled.convert("RGB")).getbbox(), None)
        self.assertEqual(ImageChops.difference(frame.convert("RGB"), empty.convert("RGB")).getbbox(), None)

    def test_required_devanagari_font_path_fails_clearly_when_missing(self):
        frame = Image.new("RGBA", (720, 1280), (20, 30, 40, 255))
        with self.assertRaisesRegex(ValueError, "required subtitle font not found"):
            _draw_dialogue_subtitle(frame, {
                "subtitle": True, "dialogue": "मराठी मजकूर",
                "subtitle_style": {"font_path": "assets/fonts/missing.ttf", "require_font": True},
            }, project_root=__import__("pathlib").Path("/tmp/untraced-test"))


if __name__ == "__main__":
    unittest.main()
