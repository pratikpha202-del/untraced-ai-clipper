"""Tests for language-preserving TTS cleanup."""
import unittest
from services.tts_text import sanitize_tts_text


class TtsTextTests(unittest.TestCase):
    def test_removes_only_known_stage_cues(self):
        self.assertEqual(sanitize_tts_text("नमस्कार [pause] मित्रांनो (laughs)!"), "नमस्कार मित्रांनो !")

    def test_preserves_spoken_parenthetical_content(self):
        self.assertEqual(sanitize_tts_text("तो म्हणाला (मला माहीत नाही) आणि निघून गेला."), "तो म्हणाला (मला माहीत नाही) आणि निघून गेला.")

    def test_normalizes_whitespace_and_unicode(self):
        self.assertEqual(sanitize_tts_text("  Hello\\u200b   world  "), "Hello world")

    def test_rejects_text_containing_only_directions(self):
        with self.assertRaisesRegex(ValueError, "empty after removing"):
            sanitize_tts_text("[pause] (laughs)")


if __name__ == "__main__":
    unittest.main()
