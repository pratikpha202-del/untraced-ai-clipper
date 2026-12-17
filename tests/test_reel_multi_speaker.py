import json
import tempfile
import unittest
from pathlib import Path

from services.reel_multi_speaker import MultiSpeakerSceneError, validate_multi_speaker_scene


class MultiSpeakerSceneTests(unittest.TestCase):
    def _assignment(self, root, speaker, rig, intervals):
        masks = root / f"{speaker}_masks"
        chars = root / f"{speaker}_chars"
        masks.mkdir()
        chars.mkdir()
        for index in range(1, 4):
            name = f"frame_{index:06d}.png"
            (masks / name).write_bytes(b"mask")
            (chars / name).write_bytes(b"rgba")
        manifest = root / f"{speaker}_tracking.json"
        manifest.write_text(json.dumps({
            "identity_binding_status": "verified",
            "speaker_track_id": speaker,
            "tracker": "test-identity-tracker",
            "fps": 1,
            "frame_count": 3,
        }), encoding="utf-8")
        return {
            "speaker_track_id": speaker,
            "rig_instance_id": rig,
            "mask_dir": str(masks),
            "character_frames_dir": str(chars),
            "tracking_manifest": str(manifest),
            "speech_intervals": intervals,
        }

    def test_two_main_speakers_get_distinct_rigs_and_can_overlap(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            result = validate_multi_speaker_scene([
                self._assignment(root, "face-A", "rig-A", [(0.0, 1.5)]),
                self._assignment(root, "face-B", "rig-B", [(1.0, 2.0)]),
            ], fps=1, frame_count=3)
            self.assertEqual(result["speaker_count"], 2)
            self.assertEqual(result["simultaneous_speech"][0]["mode"], "simultaneous_independent_lipsync")
            self.assertNotEqual(result["assignments"][0]["rig_instance_id"],
                                result["assignments"][1]["rig_instance_id"])


    def test_refuses_missing_identity_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            item = self._assignment(root, "face-A", "rig-A", [(0, 1)])
            item.pop("tracking_manifest")
            with self.assertRaisesRegex(MultiSpeakerSceneError, "no identity-tracking manifest"):
                validate_multi_speaker_scene([item], fps=1, frame_count=3)

    def test_refuses_unverified_or_mismatched_identity_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            item = self._assignment(root, "face-A", "rig-A", [(0, 1)])
            manifest = Path(item["tracking_manifest"])
            manifest.write_text(json.dumps({
                "identity_binding_status": "unverified",
                "speaker_track_id": "face-A",
                "tracker": "weak-centroid-association",
                "fps": 1,
                "frame_count": 3,
            }), encoding="utf-8")
            with self.assertRaisesRegex(MultiSpeakerSceneError, "not verified"):
                validate_multi_speaker_scene([item], fps=1, frame_count=3)
            manifest.write_text(json.dumps({
                "identity_binding_status": "verified",
                "speaker_track_id": "face-B",
                "tracker": "test-identity-tracker",
                "fps": 1,
                "frame_count": 3,
            }), encoding="utf-8")
            with self.assertRaisesRegex(MultiSpeakerSceneError, "belongs to another track"):
                validate_multi_speaker_scene([item], fps=1, frame_count=3)

    def test_refuses_reusing_same_rig_for_two_people(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaisesRegex(MultiSpeakerSceneError, "separate 2D character"):
                validate_multi_speaker_scene([
                    self._assignment(root, "face-A", "same-rig", [(0, 1)]),
                    self._assignment(root, "face-B", "same-rig", [(1, 2)]),
                ], fps=1, frame_count=3)

    def test_refuses_speech_interval_beyond_scene_duration(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            item = self._assignment(root, "face-A", "rig-A", [(0.0, 4.0)])
            with self.assertRaisesRegex(MultiSpeakerSceneError, "outside the scene duration"):
                validate_multi_speaker_scene([item], fps=1, frame_count=3)

    def test_refuses_non_finite_speech_timestamps(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            item = self._assignment(root, "face-A", "rig-A", [(float("nan"), 0.05)])
            with self.assertRaisesRegex(MultiSpeakerSceneError, "outside the scene duration"):
                validate_multi_speaker_scene([item], fps=1, frame_count=3)

    def test_refuses_incomplete_character_sequence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            item = self._assignment(root, "face-A", "rig-A", [(0, 1)])
            (Path(item["character_frames_dir"]) / "frame_000003.png").unlink()
            with self.assertRaisesRegex(MultiSpeakerSceneError, "character frames are incomplete"):
                validate_multi_speaker_scene([item], fps=1, frame_count=3)


if __name__ == "__main__":
    unittest.main()
