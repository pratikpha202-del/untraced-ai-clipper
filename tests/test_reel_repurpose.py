import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from services.reel_repurpose import create_reel_output, probe_duration


class ReelRepurposeTests(unittest.TestCase):
    def test_missing_source_rejected_before_ffmpeg(self):
        with self.assertRaises(FileNotFoundError):
            create_reel_output("/not/a/source.mp4", "/tmp/out.mp4")

    def test_selected_duration_is_applied_to_ffmpeg(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "source.mp4"
            source.write_bytes(b"source")
            output = Path(folder) / "out.mp4"
            with patch("services.reel_repurpose.probe_duration", return_value=60), patch("services.reel_repurpose.subprocess.run") as run:
                run.return_value = None
                with patch("services.reel_repurpose.Path.is_file", return_value=True), patch("services.reel_repurpose.Path.stat") as stat:
                    stat.return_value.st_size = 2048
                    create_reel_output(str(source), str(output), 30)
                command = run.call_args.args[0]
                self.assertEqual(command[command.index("-t") + 1], "30")

    def test_invalid_selected_duration_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "source.mp4"
            source.write_bytes(b"source")
            with patch("services.reel_repurpose.probe_duration", return_value=60):
                with self.assertRaisesRegex(ValueError, "Maximum output duration"):
                    create_reel_output(str(source), str(Path(folder) / "out.mp4"), 45)

    def test_duration_range_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "source.mp4"
            source.write_bytes(b"source")
            with patch("services.reel_repurpose.subprocess.run") as run:
                run.return_value.stdout = "2.0"
                with self.assertRaisesRegex(ValueError, "between 3 seconds"):
                    create_reel_output(str(source), str(Path(folder) / "out.mp4"))
                self.assertEqual(run.call_count, 1)


if __name__ == "__main__":
    unittest.main()
