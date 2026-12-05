import json
import tempfile
import unittest
from pathlib import Path
from PIL import Image, ImageChops

from untraced_2d_engine.engine import (
    _apply_rig_idle_motion,
    _resolve_rig_transforms,
    render_project,
)


class VisualQualityTests(unittest.TestCase):
    def test_idle_motion_is_bounded_and_deterministic(self):
        part = {"idle_motion": {
            "frequency_hz": 0.25,
            "y_amplitude": 2.0,
            "scale_amplitude": 0.01,
        }}
        base = {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}
        first = _apply_rig_idle_motion(base, part, 1.0)
        repeated = _apply_rig_idle_motion(base, part, 1.0)
        self.assertEqual(first, repeated)
        self.assertNotEqual(first["y"], base["y"])
        self.assertNotEqual(first["scale"], base["scale"])
        with self.assertRaises(ValueError):
            _apply_rig_idle_motion(base, {"idle_motion": {"y_amplitude": 5}}, 1.0)

    def test_rigid_head_lock_clamps_motion_and_ignores_torso_breathing_scale(self):
        rig = [
            {"id": "torso", "x": 0, "y": 0, "scale": 1,
             "idle_motion": {"frequency_hz": 0.25, "scale_amplitude": 0.015}},
            {"id": "head", "parent": "torso", "x": 0, "y": -20, "scale": 1,
             "constraints": {"rigid_head": True, "max_translation_px": 2, "max_rotation_degrees": 1}},
        ]
        motions = {"head": {"keyframes": [{"time": 0, "x": 20, "y": -60, "rotation": 15, "scale": 2}]}}
        state = _resolve_rig_transforms(
            rig, motions, 0.5,
            {"x": 100, "y": 100, "scale": 1, "rotation": 0, "opacity": 1},
        )["head"]
        self.assertAlmostEqual(state["x"], 102.02, delta=0.1)
        self.assertAlmostEqual(state["y"], 77.78, delta=0.1)
        self.assertAlmostEqual(state["rotation"], 1)
        self.assertAlmostEqual(state["scale"], 1)

    def test_rendered_idle_pose_changes_between_frames(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            Image.new("RGBA", (1080, 1920), (12, 12, 20, 255)).save(root / "bg.png")
            Image.new("RGBA", (80, 100), (180, 130, 100, 255)).save(root / "torso.png")
            project = {
                "fps": 2,
                "characters": {"hero": {"rig": [
                    {"id": "torso", "asset": "torso.png", "x": 0, "y": 0,
                     "idle_motion": {"frequency_hz": 0.25, "y_amplitude": 3.0,
                                     "scale_amplitude": 0.01}}
                ]}},
                "scenes": [{
                    "duration": 1,
                    "background": "bg.png",
                    "sprites": [{"character_id": "hero", "x": 540, "y": 960, "scale": 1}],
                }],
            }
            project_path = root / "project.json"
            project_path.write_text(json.dumps(project), encoding="utf-8")
            render_project(project_path, root / "frames", aspect="9:16", fps=2)
            first = Image.open(root / "frames" / "frame_000000.png").convert("RGBA")
            second = Image.open(root / "frames" / "frame_000001.png").convert("RGBA")
            self.assertIsNotNone(ImageChops.difference(first.convert("RGB"), second.convert("RGB")).getbbox())

    def test_directional_rim_light_only_changes_character_edge(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            Image.new("RGBA", (1080, 1920), (12, 12, 20, 255)).save(root / "bg.png")
            Image.new("RGBA", (20, 30), (100, 100, 100, 255)).save(root / "body.png")
            project = {
                "fps": 1,
                "characters": {"hero": {"rig": [
                    {"id": "body", "asset": "body.png", "x": 0, "y": 0}
                ]}},
                "scenes": [{
                    "duration": 1,
                    "background": "bg.png",
                    "sprites": [{
                        "character_id": "hero", "x": 540, "y": 960, "scale": 1,
                        "rim_lights": [
                            {"direction": "left", "color": [145, 190, 245],
                             "intensity": 0.3, "edge_width": 4, "softness": 0}
                        ],
                    }],
                }],
            }
            project_path = root / "project.json"
            project_path.write_text(json.dumps(project), encoding="utf-8")
            render_project(project_path, root / "frames", aspect="9:16", fps=1)
            frame = Image.open(root / "frames" / "frame_000000.png").convert("RGBA")
            edge = frame.getpixel((530, 960))
            center = frame.getpixel((540, 960))
            self.assertGreater(edge[2], edge[0])
            self.assertEqual(center[:3], (100, 100, 100))


if __name__ == "__main__":
    unittest.main()