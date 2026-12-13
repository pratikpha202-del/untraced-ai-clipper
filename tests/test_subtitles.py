import unittest
from types import SimpleNamespace
from unittest.mock import patch

from services.subtitles import _timestamp, create_srt


class SubtitleTests(unittest.TestCase):
    def test_timestamp(self):
        self.assertEqual(_timestamp(65.432), "00:01:05,432")

    def test_timestamp_rounding(self):
        self.assertEqual(_timestamp(1.9996), "00:00:02,000")

    def test_create_srt_uses_word_level_timestamps_when_available(self):
        words = [
            SimpleNamespace(start=0.1, end=0.4, word=" नमस्कार"),
            SimpleNamespace(start=0.45, end=0.8, word=" मित्रांनो"),
        ]
        segment = SimpleNamespace(start=0.1, end=0.8, text="नमस्कार मित्रांनो", words=words)
        model = SimpleNamespace(transcribe=lambda *a, **k: ([segment], None))
        with patch("faster_whisper.WhisperModel", return_value=model, create=True) as whisper:
            import sys
            with patch.dict(sys.modules, {"faster_whisper": SimpleNamespace(WhisperModel=whisper)}):
                import tempfile
                from pathlib import Path
                with tempfile.TemporaryDirectory() as temp:
                    output = Path(temp) / "captions.srt"
                    create_srt("voice.wav", str(output))
                    result = output.read_text(encoding="utf-8")
        self.assertIn("00:00:00,100 --> 00:00:00,400", result)
        self.assertIn("00:00:00,450 --> 00:00:00,800", result)
        self.assertIn("नमस्कार", result)
        self.assertIn("मित्रांनो", result)

    def test_create_srt_falls_back_to_segment_timing(self):
        segment = SimpleNamespace(start=0.2, end=1.0, text="Hello", words=[])
        model = SimpleNamespace(transcribe=lambda *a, **k: ([segment], None))
        import sys, tempfile
        from pathlib import Path
        with patch.dict(sys.modules, {"faster_whisper": SimpleNamespace(WhisperModel=lambda *a, **k: model)}):
            with tempfile.TemporaryDirectory() as temp:
                output = Path(temp) / "captions.srt"
                create_srt("voice.wav", str(output))
                result = output.read_text(encoding="utf-8")
        self.assertIn("00:00:00,200 --> 00:00:01,000", result)


if __name__ == "__main__":
    unittest.main()
