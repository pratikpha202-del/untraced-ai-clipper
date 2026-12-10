import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from untraced_2d_engine.engine import render_project
from untraced_2d_engine.external_animation_adapters import (
    AnimationAdapterError, adapter_manifest, available_adapters,
    build_command, render_external_animation,
)


class ExternalAnimationAdapterTests(unittest.TestCase):
    def test_blender_command_is_headless_png_sequence_and_no_shell(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cmd = build_command("blender-grease-pencil", "/usr/bin/blender",
                                root / "scene.blend", root, 12, 3, 14)
            self.assertIn("--background", cmd)
            self.assertIn("--render-anim", cmd)
            self.assertIn("--render-format", cmd)
            self.assertEqual(cmd[cmd.index("--render-format") + 1].lower(), "png")
            self.assertTrue(cmd[cmd.index("--render-output") + 1].endswith("frame_"))

    def test_synfig_command_uses_png_and_frame_time_range(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cmd = build_command("synfig", "/usr/bin/synfig",
                                root / "scene.sif", root, 24, 1, 25)
            self.assertIn("png", cmd)
            self.assertIn("--fps", cmd)
            self.assertIn("--end-time", cmd)

    def test_unknown_adapter_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(AnimationAdapterError):
                build_command("unknown", "x", root / "x", root, 24, 1, 2)

    def test_uninstalled_tool_returns_terminal_status_not_pending(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "scene.blend"
            project.write_bytes(b"blend")
            result = render_external_animation(project, Path(tmp) / "out", which=lambda _: None)
            self.assertEqual(result["status"], "adapter_unavailable")

    def test_success_requires_actual_nonempty_png_frames(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = root / "scene.blend"
            project.write_bytes(b"blend")
            def runner(command, **kwargs):
                self.assertFalse(kwargs["shell"])
                output_prefix = Path(command[command.index("--render-output") + 1])
                (output_prefix.parent / "frame_0001.png").write_bytes(b"png")
                return Mock(returncode=0, stdout="", stderr="")
            result = render_external_animation(
                project, root / "out", which=lambda _: "/usr/bin/blender", runner=runner
            )
            self.assertEqual(result["status"], "rendered")
            manifest = adapter_manifest(result, fps=24)
            self.assertEqual(manifest["frame_count"], 1)
            self.assertEqual(manifest["format"], "png_sequence")


    def test_engine_dispatches_blend_project_to_external_adapter(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "scene.blend"
            project.write_bytes(b"blend")
            with patch(
                "untraced_2d_engine.external_animation_adapters.render_external_animation",
                return_value={"status": "rendered", "adapter": "blender-grease-pencil",
                              "frames": [str(Path(tmp) / "out" / "frame_000000.png")]}
            ) as render:
                result = render_project(project, Path(tmp) / "out", fps=24)
            render.assert_called_once()
            self.assertEqual(result["external_adapter"], "blender-grease-pencil")
            self.assertEqual(result["frames"], 1)

    def test_zero_exit_without_frames_is_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = root / "scene.blend"
            project.write_bytes(b"blend")
            result = render_external_animation(
                project, root / "out", which=lambda _: "/usr/bin/blender",
                runner=lambda *a, **k: Mock(returncode=0, stdout="", stderr="")
            )
            self.assertEqual(result["status"], "adapter_failed")

    def test_rigby2d_command_uses_documented_headless_png_render(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cmd = build_command("rigby2d", "/usr/bin/rigby",
                                root / "hero.rigby", root, 24, 1, 24)
            self.assertEqual(cmd[:3], ["/usr/bin/rigby", "render", str(root / "hero.rigby")])
            self.assertIn("--all", cmd)
            self.assertIn("--format", cmd)
            self.assertEqual(cmd[cmd.index("--format") + 1], "png")
            self.assertEqual(cmd[cmd.index("--engine") + 1], "chromium")
            self.assertIn("--json", cmd)

    def test_rigby2d_project_dispatches_and_normalizes_png_frames(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = root / "hero.rigby"
            project.write_bytes(b"rigby-project")
            output = root / "out"
            def runner(command, **kwargs):
                self.assertFalse(kwargs["shell"])
                self.assertIn("--all", command)
                out_dir = Path(command[command.index("--out") + 1])
                (out_dir / "hero_walk_0000.png").write_bytes(b"png-a")
                (out_dir / "hero_walk_0001.png").write_bytes(b"png-b")
                return Mock(returncode=0, stdout='{"status":"rendered"}', stderr="")
            result = render_external_animation(
                project, output, which=lambda _: "/usr/bin/rigby", runner=runner
            )
            self.assertEqual(result["status"], "rendered")
            self.assertEqual(result["adapter"], "rigby2d")
            self.assertEqual(len(result["frames"]), 2)
            self.assertTrue(Path(result["frames"][0]).name == "frame_000000.png")
            self.assertEqual(Path(result["frames"][1]).read_bytes(), b"png-b")

    def test_rigby2d_unavailable_is_reported_without_paid_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "hero.rigby"
            project.write_bytes(b"rigby-project")
            result = render_external_animation(
                project, Path(tmp) / "out", which=lambda _: None
            )
            self.assertEqual(result["status"], "adapter_unavailable")
            self.assertIn("rigby is not installed", result["reason"])


if __name__ == "__main__":
    unittest.main()
