import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from services.reel_repurpose import create_reel_output, probe_duration


class ReelRepurposeTests(unittest.TestCase):
    def test_missing_source_rejected_before_ffmpeg(self):
        with self.assertRaises(FileNotFoundError):
            create_reel_output("/not/a/source.mp4", "/tmp/out.mp4")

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
