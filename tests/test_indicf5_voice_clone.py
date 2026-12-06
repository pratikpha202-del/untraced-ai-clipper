import tempfile
import unittest
import wave
from pathlib import Path

from services.indicf5_voice_clone import IndicF5VoiceError, IndicF5VoiceCloneSynthesizer


def make_reference(path):
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(24000)
        wav.writeframes(b"\x00\x00" * 2000)


class IndicF5VoiceCloneTests(unittest.TestCase):
    def test_requires_explicit_consent(self):
        with self.assertRaisesRegex(IndicF5VoiceError, "consent"):
            IndicF5VoiceCloneSynthesizer({}, consent_confirmed=False)

    def test_requires_local_wav_and_transcript(self):
        with tempfile.TemporaryDirectory() as temp:
            ref = Path(temp) / "voice.wav"
            make_reference(ref)
            with self.assertRaisesRegex(IndicF5VoiceError, "transcript"):
                IndicF5VoiceCloneSynthesizer(
                    {"patya": {"audio_path": str(ref), "language": "mr"}},
                    consent_confirmed=True)

    def test_rejects_wrong_language_for_voice_profile(self):
        with tempfile.TemporaryDirectory() as temp:
            ref = Path(temp) / "voice.wav"
            make_reference(ref)
            synth = IndicF5VoiceCloneSynthesizer(
                {"patya": {"audio_path": str(ref), "transcript": "नमस्कार", "language": "mr"}},
                consent_confirmed=True, model=object())
            with self.assertRaisesRegex(IndicF5VoiceError, "recorded for mr"):
                synth("Hello", "en", "patya", Path(temp) / "out.wav")

    def test_rejects_unknown_profile_before_loading_model(self):
        with tempfile.TemporaryDirectory() as temp:
            ref = Path(temp) / "voice.wav"
            make_reference(ref)
            synth = IndicF5VoiceCloneSynthesizer(
                {"patya": {"audio_path": str(ref), "transcript": "नमस्कार", "language": "mr"}},
                consent_confirmed=True, model=object())
            with self.assertRaisesRegex(IndicF5VoiceError, "unknown local voice"):
                synth("नमस्कार", "mr", "unknown", Path(temp) / "out.wav")


if __name__ == "__main__":
    unittest.main()
