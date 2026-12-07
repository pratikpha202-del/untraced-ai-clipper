import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

from services.export_validation import ExportValidationError, validate_video_export


class ExportValidationTests(unittest.TestCase):
    def _file(self, folder, name="final.mp4"):
        path = Path(folder) / name
        path.write_bytes(b"mp4-data")
        return path

    @patch("services.export_validation.shutil.which", return_value="/usr/bin/ffprobe")
    @patch("services.export_validation.subprocess.run")
    def test_accepts_valid_video_with_audio_and_expected_size(self, run, _which):
        run.return_value = Mock(stdout=json.dumps({
            "format": {"duration": "12.5"},
            "streams": [
                {"codec_type": "video", "width": 1920, "height": 1080},
                {"codec_type": "audio"},
            ],
        }))
        with tempfile.TemporaryDirectory() as temp:
            path = self._file(temp)
            report = validate_video_export(str(path), expected_width=1920, expected_height=1080)
        self.assertTrue(report["valid"])
        self.assertEqual(report["duration_seconds"], 12.5)
        self.assertTrue(report["has_audio"])

    @patch("services.export_validation.shutil.which", return_value="/usr/bin/ffprobe")
    @patch("services.export_validation.subprocess.run")
    def test_rejects_missing_audio(self, run, _which):
        run.return_value = Mock(stdout=json.dumps({
            "format": {"duration": "5"},
            "streams": [{"codec_type": "video", "width": 1080, "height": 1920}],
        }))
        with tempfile.TemporaryDirectory() as temp:
            path = self._file(temp)
            with self.assertRaisesRegex(ExportValidationError, "audio"):
                validate_video_export(str(path))

    @patch("services.export_validation.shutil.which", return_value="/usr/bin/ffprobe")
    @patch("services.export_validation.subprocess.run")
    def test_rejects_wrong_dimensions(self, run, _which):
        run.return_value = Mock(stdout=json.dumps({
            "format": {"duration": "5"},
            "streams": [
                {"codec_type": "video", "width": 1280, "height": 720},
                {"codec_type": "audio"},
            ],
        }))
        with tempfile.TemporaryDirectory() as temp:
            path = self._file(temp)
            with self.assertRaisesRegex(ExportValidationError, "width"):
                validate_video_export(str(path), expected_width=1920)

    def test_rejects_missing_file_and_wrong_extension(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(ExportValidationError):
                validate_video_export(str(Path(temp) / "missing.mp4"))
            path = self._file(temp, "final.mov")
            with self.assertRaisesRegex(ExportValidationError, "extension"):
                validate_video_export(str(path))


if __name__ == "__main__":
    unittest.main()
