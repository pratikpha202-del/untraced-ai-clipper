import unittest
from PIL import Image, ImageChops

from untraced_2d_engine.engine import (
    _caption_font_family, _caption_language_key,
    _draw_dialogue_subtitle, _draw_title_hook_overlay,
)


class DialogueSubtitleTests(unittest.TestCase):
    def test_selected_language_controls_caption_font(self):
        self.assertEqual(_caption_font_family("Hindi", "नमस्ते"), "NotoSansDevanagari")
        self.assertEqual(_caption_font_family("Marathi", "नमस्कार"), "NotoSansDevanagari")
        self.assertEqual(_caption_font_family("English", "Hello"), "NotoSans")
        self.assertEqual(_caption_font_family("Bengali", "নমস্কার"), "NotoSansBengali")
        self.assertEqual(_caption_font_family("Tamil", "வணக்கம்"), "NotoSansTamil")

    def test_language_locale_aliases_are_normalized(self):
        self.assertEqual(_caption_language_key("mr-IN"), "mr")
        self.assertEqual(_caption_language_key("hi-IN"), "hi")
        self.assertEqual(_caption_language_key("en-US"), "en")
        self.assertEqual(_caption_language_key(None, "A title • episode"), "en")
        with self.assertRaisesRegex(ValueError, "no subtitle font mapping"):
            _caption_language_key("Klingon", "Hello")

    def test_subtitle_adds_speaker_and_dialogue_to_frame(self):
        frame = Image.new("RGBA", (720, 1280), (20, 30, 40, 255))
        result = _draw_dialogue_subtitle(frame, {
            "subtitle": True,
            "speaker": "Meera",
            "dialogue": "Can we talk for a minute?",
        })
        self.assertNotEqual(ImageChops.difference(frame.convert("RGB"), result.convert("RGB")).getbbox(), None)

    def test_short_caption_cards_advance_with_scene_time(self):
        frame = Image.new("RGBA", (720, 1280), (20, 30, 40, 255))
        scene = {"subtitle": True, "dialogue": "One two three four five six", "duration": 6}
        first = _draw_dialogue_subtitle(frame, scene, seconds=0.2)
        second = _draw_dialogue_subtitle(frame, scene, seconds=4.2)
        self.assertIsNotNone(ImageChops.difference(first.convert("RGB"), second.convert("RGB")).getbbox())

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

    def test_narration_is_rendered_when_dialogue_field_is_absent(self):
        frame = Image.new("RGBA", (720, 1280), (20, 30, 40, 255))
        result = _draw_dialogue_subtitle(frame, {
            "narration": "२५०० वर्ष पूर्व तक्षशिला की ओर आर्यमन की यात्रा",
        })
        self.assertIsNotNone(ImageChops.difference(frame.convert("RGB"), result.convert("RGB")).getbbox())

    def test_opening_title_hook_is_visible_only_in_first_five_seconds(self):
        frame = Image.new("RGBA", (720, 1280), (20, 30, 40, 255))
        visible = _draw_title_hook_overlay(frame, {"story_title": "तक्षशिला • २५०० वर्ष पूर्व"}, {}, 0, 2.0)
        hidden = _draw_title_hook_overlay(frame, {"story_title": "तक्षशिला • २५०० वर्ष पूर्व"}, {}, 0, 7.0)
        self.assertIsNotNone(ImageChops.difference(frame.convert("RGB"), visible.convert("RGB")).getbbox())
        self.assertIsNone(ImageChops.difference(frame.convert("RGB"), hidden.convert("RGB")).getbbox())

    def test_required_devanagari_font_path_fails_clearly_when_missing(self):
        frame = Image.new("RGBA", (720, 1280), (20, 30, 40, 255))
        with self.assertRaisesRegex(ValueError, "required subtitle font not found"):
            _draw_dialogue_subtitle(frame, {
                "subtitle": True, "dialogue": "मराठी मजकूर",
                "subtitle_style": {"font_path": "assets/fonts/missing.ttf", "require_font": True},
            }, project_root=__import__("pathlib").Path("/tmp/untraced-test"))


if __name__ == "__main__":
    unittest.main()
