"""Synthetic MP4 integration test for the multi-speaker compositor.

This exercises the real FFmpeg extraction/mux path with generated test media.
It does not validate real-world identity tracking, segmentation, or rig quality.
"""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from services.reel_multi_speaker_compositor import compose_multi_speaker_replacement


def _run(command):
    subprocess.run(command, check=True, capture_output=True, text=True, timeout=120)


@unittest.skipUnless(
    shutil.which("ffmpeg") and shutil.which("ffprobe"),
    "FFmpeg and ffprobe are required for the synthetic MP4 integration test",
)
class MultiSpeakerCompositorE2ETests(unittest.TestCase):
    def test_renders_two_rigs_preserves_audio_and_source_duration(self):
        try:
            import cv2  # noqa: F401
            import numpy  # noqa: F401
        except ImportError:
            self.skipTest("OpenCV and NumPy are required for inpainting")

        with tempfile.TemporaryDirectory(prefix="untraced-multi-e2e-") as temporary:
            root = Path(temporary)
            source = root / "source.mp4"
            output = root / "replaced.mp4"
            _run([
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i", "color=c=gray:s=96x96:r=10:d=1.2",
                "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=1.2",
                "-c:v", "libx264", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-shortest", str(source),
            ])

            assignments = []
            for speaker, rig_id, box, color, interval in (
                ("speaker-a", "rig-a", (8, 12, 30, 70), (230, 30, 30, 255), [0.1, 0.9]),
                ("speaker-b", "rig-b", (62, 12, 84, 70), (30, 30, 230, 255), [0.4, 1.1]),
            ):
                masks = root / f"{speaker}-masks"
                chars = root / f"{speaker}-chars"
                masks.mkdir()
                chars.mkdir()
                for frame_index in range(1, 13):
                    name = f"frame_{frame_index:06d}.png"
                    mask = Image.new("L", (96, 96), 0)
                    ImageDraw.Draw(mask).rectangle(box, fill=255)
                    mask.save(masks / name)
                    rig = Image.new("RGBA", (96, 96), (0, 0, 0, 0))
                    ImageDraw.Draw(rig).rectangle(box, fill=color)
                    rig.save(chars / name)

                manifest = root / f"{speaker}-tracking.json"
                manifest.write_text(json.dumps({
                    "identity_binding_status": "verified",
                    "speaker_track_id": speaker,
                    "tracker": "synthetic-e2e-fixture",
                    "fps": 10,
                    "frame_count": 12,
                }), encoding="utf-8")
                assignments.append({
                    "speaker_track_id": speaker,
                    "rig_instance_id": rig_id,
                    "mask_dir": str(masks),
                    "character_frames_dir": str(chars),
                    "tracking_manifest": str(manifest),
                    "speech_intervals": [interval],
                })

            report = compose_multi_speaker_replacement(
                str(source), str(output), assignments, fps=10
            )
            self.assertEqual(report["speaker_count"], 2)
            self.assertEqual(report["frame_count"], 12)
            self.assertEqual(report["audio_policy"], "preserve_all_source_audio_streams")
            self.assertTrue(output.is_file())
            self.assertGreater(output.stat().st_size, 1024)

            probe = subprocess.run([
                "ffprobe", "-v", "error", "-show_entries",
                "stream=codec_type", "-of", "json", str(output),
            ], check=True, capture_output=True, text=True)
            stream_types = [
                stream["codec_type"]
                for stream in json.loads(probe.stdout).get("streams", [])
            ]
            self.assertIn("video", stream_types)
            self.assertIn("audio", stream_types)
            self.assertAlmostEqual(
                report["frame_count"] / report["fps"], 1.2, delta=0.11
            )


if __name__ == "__main__":
    unittest.main()
