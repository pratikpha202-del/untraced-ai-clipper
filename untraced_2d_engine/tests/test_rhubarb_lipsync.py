from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from untraced_2d_engine.rhubarb_lipsync import (
    RhubarbLipSyncError,
    rhubarb_audio_to_rig_state_timeline,
)


class RhubarbLipSyncTests(unittest.TestCase):
    def _audio(self, root: Path) -> Path:
        source = root / "voice.mp3"
        source.write_bytes(b"audio")
        return source

    def test_phonetic_rhubarb_cues_map_to_closed_half_open_rig(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            audio = self._audio(root)

            def runner(command, **kwargs):
                if command[0] == "ffmpeg":
                    Path(command[-1]).write_bytes(b"wav")
                else:
                    output = Path(command[command.index("--output") + 1])
                    output.write_text(json.dumps({
                        "metadata": {"duration": 1.0},
                        "mouthCues": [
                            {"start": 0.0, "end": 0.2, "value": "X"},
                            {"start": 0.2, "end": 0.4, "value": "B"},
                            {"start": 0.4, "end": 0.7, "value": "D"},
                            {"start": 0.7, "end": 1.0, "value": "X"},
                        ],
                    }), encoding="utf-8")
                return type("Result", (), {"returncode": 0, "stdout": "", "stderr": ""})()

            with patch("untraced_2d_engine.rhubarb_lipsync.subprocess.run", side_effect=runner):
                timeline = rhubarb_audio_to_rig_state_timeline(
                    audio, available_states=["closed", "half", "open"],
                    executable="/usr/bin/rhubarb", recognizer="phonetic",
                    dialog_text="नमस्कार",
                )
            self.assertEqual(timeline, [
                {"time": 0.0, "state": "closed"},
                {"time": 0.2, "state": "half"},
                {"time": 0.4, "state": "open"},
                {"time": 0.7, "state": "closed"},
            ])

    def test_exact_rhubarb_shape_assets_are_preferred(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            audio = self._audio(root)

            def runner(command, **kwargs):
                if command[0] == "ffmpeg":
                    Path(command[-1]).write_bytes(b"wav")
                else:
                    Path(command[command.index("--output") + 1]).write_text(
                        json.dumps({"metadata": {"duration": 0.5}, "mouthCues": [
                            {"start": 0, "end": 0.25, "value": "X"},
                            {"start": 0.25, "end": 0.5, "value": "D"},
                        ]}), encoding="utf-8")
                return type("Result", (), {"returncode": 0, "stdout": "", "stderr": ""})()

            shapes = list("ABCDEFGHX")
            with patch("untraced_2d_engine.rhubarb_lipsync.subprocess.run", side_effect=runner):
                timeline = rhubarb_audio_to_rig_state_timeline(
                    audio, available_states=shapes, executable="rhubarb"
                )
            self.assertEqual(timeline, [
                {"time": 0.0, "state": "X"},
                {"time": 0.25, "state": "D"},
                {"time": 0.5, "state": "X"},
            ])

    def test_missing_binary_is_explicit_not_silently_amplitude_fallback(self):
        with tempfile.TemporaryDirectory() as raw:
            audio = self._audio(Path(raw))
            with patch("untraced_2d_engine.rhubarb_lipsync.shutil.which", return_value=None):
                with self.assertRaisesRegex(RhubarbLipSyncError, "not installed"):
                    rhubarb_audio_to_rig_state_timeline(
                        audio, available_states=["closed", "half", "open"], executable=None
                    )

    def test_silence_is_inserted_for_a_gap_between_cues(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            audio = self._audio(root)

            def runner(command, **kwargs):
                if command[0] == "ffmpeg":
                    Path(command[-1]).write_bytes(b"wav")
                else:
                    Path(command[command.index("--output") + 1]).write_text(
                        json.dumps({"metadata": {"duration": 1.0}, "mouthCues": [
                            {"start": 0.0, "end": 0.2, "value": "B"},
                            {"start": 0.5, "end": 1.0, "value": "D"},
                        ]}), encoding="utf-8")
                return type("Result", (), {"returncode": 0, "stdout": "", "stderr": ""})()

            with patch("untraced_2d_engine.rhubarb_lipsync.subprocess.run", side_effect=runner):
                timeline = rhubarb_audio_to_rig_state_timeline(
                    audio, available_states=["closed", "half", "open"], executable="rhubarb"
                )
            self.assertEqual(timeline, [
                {"time": 0.0, "state": "half"},
                {"time": 0.2, "state": "closed"},
                {"time": 0.5, "state": "open"},
                {"time": 1.0, "state": "closed"},
            ])

    def test_invalid_overlapping_cues_are_rejected(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            audio = self._audio(root)

            def runner(command, **kwargs):
                if command[0] == "ffmpeg":
                    Path(command[-1]).write_bytes(b"wav")
                else:
                    Path(command[command.index("--output") + 1]).write_text(
                        json.dumps({"metadata": {"duration": 1.0}, "mouthCues": [
                            {"start": 0.0, "end": 0.6, "value": "B"},
                            {"start": 0.5, "end": 1.0, "value": "D"},
                        ]}), encoding="utf-8")
                return type("Result", (), {"returncode": 0, "stdout": "", "stderr": ""})()

            with patch("untraced_2d_engine.rhubarb_lipsync.subprocess.run", side_effect=runner):
                with self.assertRaisesRegex(RhubarbLipSyncError, "overlapping"):
                    rhubarb_audio_to_rig_state_timeline(
                        audio, available_states=["closed", "half", "open"], executable="rhubarb"
                    )


if __name__ == "__main__":
    unittest.main()
