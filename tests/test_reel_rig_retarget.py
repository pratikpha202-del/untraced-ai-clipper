import json
from pathlib import Path
import tempfile
import unittest

from PIL import Image

from services.reel_rig_retarget import RigRetargetError, retarget_rig_frames


class ReelRigRetargetTests(unittest.TestCase):
    def _inputs(self, root):
        pose = root / "pose.json"
        pose.write_text(json.dumps({
            "fps": 30,
            "targets": [{
                "center_x": 0.5, "center_y": 0.55, "scale": 1.0,
                "rotation_degrees": 0.0, "confidence": 0.9, "visible": True,
            }],
        }), encoding="utf-8")
        frames = root / "rig"
        frames.mkdir()
        sprite = Image.new("RGBA", (40, 80), (0, 0, 0, 0))
        for x in range(10, 30):
            for y in range(5, 75):
                sprite.putpixel((x, y), (200, 40, 30, 255))
        sprite.save(frames / "frame_000001.png")
        return pose, frames

    def test_retargets_rgba_sprite_to_source_canvas(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            pose, frames = self._inputs(root)
            output = root / "out"
            report = retarget_rig_frames(str(pose), str(frames), str(output),
                                         canvas_width=320, canvas_height=180)
            self.assertEqual(report["frame_count"], 1)
            with Image.open(output / "frame_000001.png") as result:
                self.assertEqual(result.size, (320, 180))
                self.assertEqual(result.mode, "RGBA")
                self.assertGreater(result.getchannel("A").getbbox()[2], 0)

    def test_refuses_missing_pose_track(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            pose, frames = self._inputs(root)
            data = json.loads(pose.read_text())
            data["targets"][0]["visible"] = False
            pose.write_text(json.dumps(data))
            with self.assertRaises(RigRetargetError):
                retarget_rig_frames(str(pose), str(frames), str(root / "out"),
                                    canvas_width=320, canvas_height=180)

    def test_refuses_frame_count_mismatch(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            pose, frames = self._inputs(root)
            (frames / "frame_000002.png").write_bytes(b"unexpected")
            with self.assertRaises(RigRetargetError):
                retarget_rig_frames(str(pose), str(frames), str(root / "out"),
                                    canvas_width=320, canvas_height=180)


if __name__ == "__main__":
    unittest.main()
