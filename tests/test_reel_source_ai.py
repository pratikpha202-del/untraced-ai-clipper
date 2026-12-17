from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from services.reel_repurpose import create_reel_output
from services.reel_source_ai import target_language


class ReelSourceAiTests(unittest.TestCase):
    def test_language_selection_uses_requested_language_or_detected_source(self):
        self.assertEqual(target_language("mr", "en"), ("Marathi", "mr-IN-AarohiNeural"))
        self.assertEqual(target_language("hi", "mr"), ("Hindi", "hi-IN-SwaraNeural"))
        self.assertEqual(target_language("auto", "mr-IN"), ("Marathi", "mr-IN-AarohiNeural"))
        self.assertEqual(target_language("auto", "en"), ("English", "en-US-AriaNeural"))

    def test_ai_narration_replaces_source_audio_track(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.mp4"
            narration = root / "narration.mp3"
            output = root / "output.mp4"
            source.write_bytes(b"source")
            narration.write_bytes(b"ai narration")

            def fake_ffmpeg(command, **kwargs):
                Path(command[-1]).write_bytes(b"x" * 2048)
                return subprocess.CompletedProcess(command, 0, "", "")

            with patch("services.reel_repurpose.probe_duration", return_value=45.0), \
                 patch("services.reel_repurpose.subprocess.run", side_effect=fake_ffmpeg) as run:
                result = create_reel_output(
                    str(source), str(output), 30, narration_audio=str(narration)
                )

            self.assertEqual(result, str(output.resolve()))
            command = run.call_args.args[0]
            self.assertIn("1:a:0", command)
            self.assertNotIn("0:a?", command)
            self.assertIn("-t", command)
            self.assertEqual(command[command.index("-t") + 1], "30")
            self.assertIn("-af", command)
            self.assertIn("apad", command)


if __name__ == "__main__":
    unittest.main()
