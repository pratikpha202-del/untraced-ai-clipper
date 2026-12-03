"""Tests for the opt-in, local-only OpenBone adapter."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from services.openbone_video_provider import (
    OpenBoneProviderError,
    OpenBoneVideoProvider,
)


class OpenBoneVideoProviderTests(unittest.TestCase):
    def test_availability_never_installs_or_calls_paid_services(self):
        provider = OpenBoneVideoProvider()
        with patch("services.openbone_video_provider.shutil.which", side_effect=["/usr/bin/openbone", "/usr/bin/ffmpeg"]):
            result = provider.availability()
        self.assertTrue(result["available"])
        self.assertFalse(result["network_install"])
        self.assertFalse(result["paid_services"])

    def test_missing_prerequisites_fail_without_download_or_paid_fallback(self):
        provider = OpenBoneVideoProvider()
        with patch("services.openbone_video_provider.shutil.which", return_value=None):
            with self.assertRaisesRegex(OpenBoneProviderError, "No automatic download or paid fallback"):
                provider._require_tools()

    def test_rejects_non_openbone_project(self):
        provider = OpenBoneVideoProvider()
        with self.assertRaisesRegex(ValueError, r"\.obone"):
            provider.validate("project.json")

    def test_rejects_invalid_fps_and_scale_before_execution(self):
        provider = OpenBoneVideoProvider()
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "test.obone"
            project.write_text("{}", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "fps"):
                provider.generate(str(project), str(Path(tmp) / "out.mp4"), fps=90)
            with self.assertRaisesRegex(ValueError, "scale"):
                provider.generate(str(project), str(Path(tmp) / "out.mp4"), scale=9)
            with self.assertRaisesRegex(ValueError, "duration"):
                provider.generate(str(project), str(Path(tmp) / "out.mp4"), duration=700)

    def test_generate_validates_then_exports_and_stages_output(self):
        provider = OpenBoneVideoProvider()
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "episode.obone"
            project.write_text("{}", encoding="utf-8")
            target = Path(tmp) / "final.mp4"

            def fake_run(args):
                if args[0] == "validate":
                    return type("Result", (), {"stdout": "OK"})()
                out_dir = Path(args[args.index("--out") + 1])
                (out_dir / "episode.mp4").write_bytes(b"local-mp4")
                return type("Result", (), {"stdout": "rendered"})()

            with patch.object(provider, "_require_tools"), patch.object(provider, "_run", side_effect=fake_run) as run:
                result = provider.generate(str(project), str(target), animation="talk", fps=24, duration=6)
            self.assertEqual(target.read_bytes(), b"local-mp4")
            self.assertEqual(result["provider"], "openbone_local")
            self.assertEqual(result["cost_class"], "local")
            self.assertFalse(result["paid_services"])
            self.assertEqual(run.call_args_list[0].args[0][0], "validate")
            self.assertEqual(run.call_args_list[1].args[0][:3], ["export", str(project.resolve()), "--format"])
            self.assertIn("--duration", run.call_args_list[1].args[0])
            self.assertIn("6.0", run.call_args_list[1].args[0])

    def test_failed_render_does_not_replace_existing_output(self):
        provider = OpenBoneVideoProvider()
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "episode.obone"
            project.write_text("{}", encoding="utf-8")
            target = Path(tmp) / "final.mp4"
            target.write_bytes(b"previous-good-file")

            def fake_run(args):
                if args[0] == "validate":
                    return type("Result", (), {"stdout": "OK"})()
                return type("Result", (), {"stdout": ""})()

            with patch.object(provider, "_require_tools"), patch.object(provider, "_run", side_effect=fake_run):
                with self.assertRaisesRegex(OpenBoneProviderError, "exactly one MP4"):
                    provider.generate(str(project), str(target))
            self.assertEqual(target.read_bytes(), b"previous-good-file")


if __name__ == "__main__":
    unittest.main()
