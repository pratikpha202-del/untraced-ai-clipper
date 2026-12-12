import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from untraced_2d_engine.lipsync import audio_file_to_mouth_timeline
from untraced_2d_engine.engine import (
    EngineError,
    _scene_timeline_offsets,
    _timeline_from_offset,
)


class EngineLipSyncTimelineTests(unittest.TestCase):
    def test_ffmpeg_lipsync_uses_small_environment_when_project_payload_is_large(self):
        with tempfile.TemporaryDirectory() as directory:
            audio = Path(directory) / "narration.wav"
            audio.write_bytes(b"fake-audio")
            completed = SimpleNamespace(stdout=b"\\x00\\x00" * 2000, stderr=b"")
            with patch.dict(os.environ, {"UNTRACED_RENDER_PAYLOAD": "x" * 200000}, clear=False):
                with patch("untraced_2d_engine.lipsync.subprocess.run", return_value=completed) as run:
                    timeline = audio_file_to_mouth_timeline(audio, fps=24)
            child_env = run.call_args.kwargs["env"]
            self.assertNotIn("UNTRACED_RENDER_PAYLOAD", child_env)
            self.assertIn("PATH", child_env)
            self.assertTrue(timeline)

    def test_scene_offsets_follow_final_crossfaded_timeline(self):
        offsets = _scene_timeline_offsets(
            scene_frame_counts=[72, 72, 72],
            overlaps=[12, 12],
            fps=24,
        )
        self.assertEqual(offsets, [0.0, 2.5, 5.0])

    def test_scene_timeline_carries_active_mouth_state_and_shifts_future_events(self):
        timeline = [
            {"time": 0.0, "state": "closed"},
            {"time": 1.0, "state": "open"},
            {"time": 2.0, "state": "closed"},
            {"time": 3.0, "state": "open"},
        ]
        self.assertEqual(
            _timeline_from_offset(timeline, 1.5),
            [
                {"time": 0.0, "state": "open"},
                {"time": 0.5, "state": "closed"},
                {"time": 1.5, "state": "open"},
            ],
        )

    def test_scene_timeline_before_first_event_keeps_event_delay(self):
        timeline = [{"time": 1.0, "state": "open"}]
        self.assertEqual(
            _timeline_from_offset(timeline, 0.25),
            [{"time": 0.75, "state": "open"}],
        )

    def test_scene_offsets_reject_invalid_overlap_count(self):
        with self.assertRaisesRegex(EngineError, "one overlap"):
            _scene_timeline_offsets([24, 24], [], 24)


if __name__ == "__main__":
    unittest.main()
