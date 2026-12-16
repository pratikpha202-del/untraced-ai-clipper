import json
from pathlib import Path
import tempfile
import unittest

from services.reel_speaker_pipeline import ReelPipelineNotReady, validate_replacement_bundle


class ReelSpeakerPipelineTests(unittest.TestCase):
    def _bundle(self, root, *, fps=30, count=2):
        pose = root / "pose.json"
        pose.write_text(json.dumps({
            "fps": fps,
            "targets": [
                {"frame_index": i, "visible": True} for i in range(1, count + 1)
            ],
        }), encoding="utf-8")
        masks, chars = root / "masks", root / "characters"
        masks.mkdir()
        chars.mkdir()
        for i in range(1, count + 1):
            name = f"frame_{i:06d}.png"
            (masks / name).write_bytes(b"mask")
            (chars / name).write_bytes(b"rgba")
        return pose, masks, chars

    def test_accepts_only_matching_speaker_and_frame_bundle(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            pose, masks, chars = self._bundle(root)
            result = validate_replacement_bundle(
                speaker_decision={"selected_track_id": "face-1", "ambiguous": False, "confidence": 0.9},
                pose_targets_json=str(pose), speaker_track_id="face-1",
                speaker_masks_dir=str(masks), character_frames_dir=str(chars), fps=30,
            )
            self.assertEqual(result["frame_count"], 2)
            self.assertEqual(result["speaker_track_id"], "face-1")

    def test_refuses_ambiguous_speaker(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            pose, masks, chars = self._bundle(root)
            with self.assertRaises(ReelPipelineNotReady):
                validate_replacement_bundle(
                    speaker_decision={"selected_track_id": None, "ambiguous": True, "confidence": 0.0},
                    pose_targets_json=str(pose), speaker_track_id="face-1",
                    speaker_masks_dir=str(masks), character_frames_dir=str(chars), fps=30,
                )

    def test_refuses_pose_from_different_person(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            pose, masks, chars = self._bundle(root)
            with self.assertRaises(ReelPipelineNotReady):
                validate_replacement_bundle(
                    speaker_decision={"selected_track_id": "face-1", "ambiguous": False, "confidence": 0.9},
                    pose_targets_json=str(pose), speaker_track_id="person-2",
                    speaker_masks_dir=str(masks), character_frames_dir=str(chars), fps=30,
                )

    def test_refuses_fps_or_frame_count_mismatch(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            pose, masks, chars = self._bundle(root, fps=24)
            kwargs = dict(
                speaker_decision={"selected_track_id": "face-1", "ambiguous": False, "confidence": 0.9},
                pose_targets_json=str(pose), speaker_track_id="face-1",
                speaker_masks_dir=str(masks), character_frames_dir=str(chars), fps=30,
            )
            with self.assertRaises(ReelPipelineNotReady):
                validate_replacement_bundle(**kwargs)
            pose.write_text(json.dumps({"fps": 30, "targets": [{"visible": True}]}), encoding="utf-8")
            with self.assertRaises(ReelPipelineNotReady):
                validate_replacement_bundle(**kwargs)


if __name__ == "__main__":
    unittest.main()
