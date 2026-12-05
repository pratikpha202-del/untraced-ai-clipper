import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from services.forced_alignment import (
    ForcedAlignmentError,
    MontrealForcedAligner,
    parse_phone_textgrid,
)


TEXTGRID = '''File type = "ooTextFile"
Object class = "TextGrid"

xmin = 0
xmax = 1.2
tiers? <exists>
size = 2
item []:
    item [1]:
        class = "IntervalTier"
        name = "words"
        xmin = 0
        xmax = 1.2
        intervals: size = 1
        intervals [1]:
            xmin = 0
            xmax = 1.2
            text = "hello"
    item [2]:
        class = "IntervalTier"
        name = "phones"
        xmin = 0
        xmax = 1.2
        intervals: size = 4
        intervals [1]:
            xmin = 0
            xmax = 0.2
            text = "HH"
        intervals [2]:
            xmin = 0.2
            xmax = 0.4
            text = "AH"
        intervals [3]:
            xmin = 0.4
            xmax = 0.5
            text = "sil"
        intervals [4]:
            xmin = 0.5
            xmax = 1.2
            text = "L"
'''


class PhoneTextGridTests(unittest.TestCase):
    def test_extracts_phone_tier_and_omits_silence(self):
        events = parse_phone_textgrid(TEXTGRID)
        self.assertEqual(events, [
            {"start": 0.0, "end": 0.2, "phoneme": "HH"},
            {"start": 0.2, "end": 0.4, "phoneme": "AH"},
            {"start": 0.5, "end": 1.2, "phoneme": "L"},
        ])

    def test_requires_requested_phone_tier(self):
        with self.assertRaisesRegex(ForcedAlignmentError, "not found"):
            parse_phone_textgrid(TEXTGRID, phone_tier="missing")

    def test_rejects_overlapping_phone_intervals(self):
        invalid = TEXTGRID.replace('xmax = 0.4\n            text = "AH"', 'xmax = 0.6\n            text = "AH"')
        with self.assertRaisesRegex(ForcedAlignmentError, "overlap"):
            parse_phone_textgrid(invalid)

    def test_rejects_empty_and_invalid_textgrid(self):
        with self.assertRaises(ForcedAlignmentError):
            parse_phone_textgrid("")
        with self.assertRaises(ForcedAlignmentError):
            parse_phone_textgrid('item [1]:\n class = "TextTier"\n name = "phones"')

    def test_mfa_adapter_requires_local_models(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            audio = root / "audio.wav"
            audio.write_bytes(b"not-empty")
            aligner = MontrealForcedAligner(
                acoustic_model=root / "missing.zip",
                dictionary=root / "missing.dict",
            )
            with patch("services.forced_alignment.shutil.which", return_value="/usr/bin/mfa"):
                with self.assertRaisesRegex(ForcedAlignmentError, "acoustic model not found"):
                    aligner.align(audio, "नमस्कार")


if __name__ == "__main__":
    unittest.main()
