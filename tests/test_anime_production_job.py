"""Tests for the reusable UNTRACED anime production job runner."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from services.anime_production_job import (
    AnimeProductionError,
    AnimeProductionJob,
    validate_production_assets,
)


class FakeProvider:
    def __init__(self, output: Path) -> None:
        self.output = output
        self.called = False

    def generate_from_scene_plan(self, plan, **kwargs):
        self.called = True
        self.output.parent.mkdir(parents=True, exist_ok=True)
        self.output.write_bytes(b"fake-mp4-container")
        return {"provider": "fake-local", "status": "completed"}


def _fixture(root: Path):
    (root / "backgrounds").mkdir()
    (root / "parts").mkdir()
    Image.new("RGB", (64, 64), "white").save(root / "backgrounds" / "campus.jpg")
    part = Image.new("RGBA", (32, 32), (0, 0, 0, 0))
    part.paste((255, 0, 0, 255), (0, 0, 12, 12))
    part.save(root / "parts" / "head.png")
    plan = {
        "title": "Test episode",
        "aspect_ratio": "9:16",
        "characters": {
            "pratu": {
                "description": "Consistent anime character",
                "reference_images": ["refs/pratu.png"],
                "continuity_notes": "Keep face stable",
            }
        },
        "scenes": [{
            "id": "scene_1", "duration_seconds": 4,
            "narration": "A memory begins",
            "visual_description": "College campus",
            "action": "Pratu looks around",
            "emotion": "curious",
            "camera": "slow push in",
            "character_ids": ["pratu"],
        }],
    }
    backgrounds = {"scene_1": "backgrounds/campus.jpg"}
    rigs = {"pratu": {"rig": [
        {"id": "head", "role": "head", "asset": "parts/head.png"},
    ]}}
    return plan, backgrounds, rigs


class ProductionAssetValidationTests(unittest.TestCase):
    def test_validates_background_and_transparent_parts(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            plan, backgrounds, rigs = _fixture(root)
            # Keep the asset preflight independent from the full rig-schema compiler.
            result = validate_production_assets(
                plan, assets_dir=root,
                scene_backgrounds=backgrounds, character_rigs=rigs,
            )
            self.assertEqual(result["background_scenes_checked"], ["scene_1"])
            self.assertEqual(result["character_rigs_checked"], ["pratu"])
            self.assertEqual(result["transparent_parts_checked"], 1)

    def test_rejects_path_traversal(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            plan, backgrounds, rigs = _fixture(root)
            backgrounds["scene_1"] = "../outside.jpg"
            with self.assertRaisesRegex(AnimeProductionError, "escapes"):
                validate_production_assets(
                    plan, assets_dir=root,
                    scene_backgrounds=backgrounds, character_rigs=rigs,
                )

    def test_rejects_opaque_rig_part(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            plan, backgrounds, rigs = _fixture(root)
            Image.new("RGB", (16, 16), "red").save(root / "parts" / "opaque.png")
            rigs["pratu"]["rig"][0]["asset"] = "parts/opaque.png"
            with self.assertRaisesRegex(AnimeProductionError, "alpha channel"):
                validate_production_assets(
                    plan, assets_dir=root,
                    scene_backgrounds=backgrounds, character_rigs=rigs,
                )


class ProductionJobTests(unittest.TestCase):
    def test_runs_local_provider_and_validates_video_metadata(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            plan, backgrounds, rigs = _fixture(root)
            output = root / "exports" / "episode.mp4"
            provider = FakeProvider(output)
            job = AnimeProductionJob(provider=provider)
            with patch("services.anime_production_job._probe_video", return_value={
                "duration_seconds": 4.0, "width": 720, "height": 1280,
                "has_audio": False,
            }):
                result = job.run(
                    plan, assets_dir=root, scene_backgrounds=backgrounds,
                    character_rigs=rigs, output_file=output, fps=24,
                )
            self.assertTrue(provider.called)
            self.assertEqual(result["status"], "rendered_video")
            self.assertEqual(result["media"]["duration_seconds"], 4.0)
            self.assertEqual(result["quality_review"], "required")

    def test_muxes_supplied_audio_and_verifies_final_audio_stream(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            plan, backgrounds, rigs = _fixture(root)
            output = root / "exports" / "episode.mp4"
            audio = root / "narration.wav"
            audio.write_bytes(b"fake-audio")
            provider = FakeProvider(output)

            def fake_ffmpeg(args, **kwargs):
                Path(args[-1]).write_bytes(b"audio-muxed-mp4")
                return None

            video_only = {
                "duration_seconds": 4.0, "width": 720, "height": 1280,
                "has_audio": False,
            }
            with patch("services.anime_production_job._probe_video", side_effect=[
                video_only,
                {**video_only, "has_audio": True},
            ]) as probe, patch("services.anime_production_job.shutil.which", return_value="/usr/bin/ffmpeg"), patch(
                "services.anime_production_job.subprocess.run", side_effect=fake_ffmpeg
            ) as ffmpeg_run:
                result = AnimeProductionJob(provider=provider).run(
                    plan, assets_dir=root, scene_backgrounds=backgrounds,
                    character_rigs=rigs, output_file=output, audio_file=audio, fps=24,
                )

            self.assertEqual(result["audio_status"], "muxed")
            self.assertTrue(result["media"]["has_audio"])
            self.assertEqual(probe.call_count, 2)
            ffmpeg_run.assert_called_once()

    def test_missing_audio_file_fails_before_render(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            plan, backgrounds, rigs = _fixture(root)
            provider = FakeProvider(root / "episode.mp4")
            with self.assertRaisesRegex(AnimeProductionError, "audio file not found"):
                AnimeProductionJob(provider=provider).run(
                    plan, assets_dir=root, scene_backgrounds=backgrounds,
                    character_rigs=rigs, output_file=root / "episode.mp4",
                    audio_file=root / "missing.wav",
                )
            self.assertFalse(provider.called)

    def test_does_not_render_when_assets_are_missing(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            plan, backgrounds, rigs = _fixture(root)
            (root / "parts" / "head.png").unlink()
            provider = FakeProvider(root / "episode.mp4")
            job = AnimeProductionJob(provider=provider)
            with self.assertRaises(AnimeProductionError):
                job.run(
                    plan, assets_dir=root, scene_backgrounds=backgrounds,
                    character_rigs=rigs, output_file=root / "episode.mp4",
                )
            self.assertFalse(provider.called)

    def test_rejects_invalid_fps_before_render(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            plan, backgrounds, rigs = _fixture(root)
            provider = FakeProvider(root / "episode.mp4")
            with self.assertRaisesRegex(AnimeProductionError, "fps"):
                AnimeProductionJob(provider=provider).run(
                    plan, assets_dir=root, scene_backgrounds=backgrounds,
                    character_rigs=rigs, output_file=root / "episode.mp4", fps=0,
                )
            self.assertFalse(provider.called)


if __name__ == "__main__":
    unittest.main()
