"""End-to-end orchestration tests for dialogue audio in anime production jobs."""
from __future__ import annotations

import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from services.anime_production_job import AnimeProductionError, AnimeProductionJob


class FakeProvider:
    def __init__(self, output: Path) -> None:
        self.output = output
        self.called = False

    def generate_from_scene_plan(self, plan, **kwargs):
        self.called = True
        self.output.parent.mkdir(parents=True, exist_ok=True)
        self.output.write_bytes(b"fake-mp4")
        return {"provider": "fake-local", "status": "completed"}


def _write_wav(path: Path) -> None:
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(24000)
        audio.writeframes(b"\x00\x00" * 240)


def _fixture(root: Path):
    (root / "backgrounds").mkdir()
    (root / "parts").mkdir()
    Image.new("RGB", (64, 64), "white").save(root / "backgrounds" / "campus.jpg")
    part = Image.new("RGBA", (32, 32), (0, 0, 0, 0))
    part.paste((255, 0, 0, 255), (0, 0, 12, 12))
    part.save(root / "parts" / "head.png")
    plan = {
        "title": "Dialogue integration",
        "aspect_ratio": "9:16",
        "characters": {
            "pratu": {
                "description": "Consistent character",
                "reference_images": ["refs/pratu.png"],
                "continuity_notes": "Keep face stable",
            }
        },
        "scenes": [{
            "id": "scene_1", "duration_seconds": 4,
            "narration": "A memory begins",
            "visual_description": "College campus",
            "action": "Pratu speaks",
            "emotion": "warm",
            "camera": "slow push in",
            "character_ids": ["pratu"],
        }],
    }
    return plan, {"scene_1": "backgrounds/campus.jpg"}, {
        "pratu": {"rig": [{"id": "head", "role": "head", "asset": "parts/head.png"}]}
    }


class AnimeDialogueIntegrationTests(unittest.TestCase):
    def test_dialogue_is_synthesized_before_rendered_and_muxed_into_final_mp4(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            plan, backgrounds, rigs = _fixture(root)
            output = root / "exports" / "episode.mp4"
            provider = FakeProvider(output)
            synthesized = []

            def synthesize(text, language, voice_id, path):
                synthesized.append((text, language, voice_id))
                _write_wav(path)

            def fake_timeline_ffmpeg(command, **kwargs):
                Path(command[-1]).write_bytes(b"RIFF" + b"\x00" * 80)
                return None

            video_only = {
                "duration_seconds": 4.0, "width": 720, "height": 1280,
                "has_audio": False,
            }
            with patch("services.dialogue_audio.shutil.which", return_value="/usr/bin/ffmpeg"), patch(
                "services.dialogue_audio.subprocess.run", side_effect=fake_timeline_ffmpeg
            ), patch("services.anime_production_job._probe_video", side_effect=[
                video_only, {**video_only, "has_audio": True},
            ]), patch("services.anime_production_job._mux_audio") as mux:
                result = AnimeProductionJob(provider=provider).run(
                    plan,
                    assets_dir=root,
                    scene_backgrounds=backgrounds,
                    character_rigs=rigs,
                    output_file=output,
                    dialogue=[{
                        "character_id": "pratu", "language": "mr",
                        "text": "कसा आहेस?", "start_seconds": 0.5,
                    }],
                    voice_profiles={"pratu": {"mr": "satvik"}},
                    synthesizer=synthesize,
                )

            self.assertEqual(synthesized, [("कसा आहेस?", "mr", "satvik")])
            self.assertTrue(provider.called)
            self.assertEqual(result["audio_status"], "dialogue_rendered_muxed")
            self.assertEqual(result["dialogue"]["line_count"], 1)
            self.assertTrue(result["media"]["has_audio"])
            mux.assert_called_once()
            self.assertTrue(output.is_file())

    def test_optional_talking_scene_router_receives_synthesized_dialogue_timeline(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            plan, backgrounds, rigs = _fixture(root)
            output = root / "exports" / "episode.mp4"
            provider = FakeProvider(output)
            observed = {}

            class FakeHybridRouter:
                def __init__(self, **kwargs):
                    observed.update(kwargs)

                def generate_from_scene_plan(self, plan, **kwargs):
                    observed["routed_scene_ids"] = [scene["id"] for scene in plan["scenes"]]
                    observed["dialogue_audio_exists_during_render"] = observed["dialogue_audio_file"].is_file()
                    Path(kwargs["output_file"]).write_bytes(b"hybrid-mp4")
                    return {"provider": "hybrid_scene_router", "status": "completed"}

            def synthesize(text, language, voice_id, path):
                _write_wav(path)

            def fake_timeline_ffmpeg(command, **kwargs):
                Path(command[-1]).write_bytes(b"RIFF" + b"\\x00" * 80)
                return None

            video_only = {
                "duration_seconds": 4.0, "width": 1080, "height": 1920,
                "has_audio": False,
            }
            with patch("services.dialogue_audio.shutil.which", return_value="/usr/bin/ffmpeg"), patch(
                "services.dialogue_audio.subprocess.run", side_effect=fake_timeline_ffmpeg
            ), patch("services.anime_production_job._probe_video", side_effect=[
                video_only, {**video_only, "has_audio": True},
            ]), patch("services.anime_production_job._mux_audio"), patch(
                "services.hybrid_anime_scene_provider.HybridAnimeSceneProvider", FakeHybridRouter
            ):
                result = AnimeProductionJob(provider=provider).run(
                    plan,
                    assets_dir=root,
                    scene_backgrounds=backgrounds,
                    character_rigs=rigs,
                    output_file=output,
                    dialogue=[{
                        "character_id": "pratu", "language": "mr",
                        "text": "कसा आहेस?", "start_seconds": 0.5,
                    }],
                    voice_profiles={"pratu": {"mr": "satvik"}},
                    synthesizer=synthesize,
                    talking_scene_provider=object(),
                    talking_scene_config={
                        "scene_1": {"reference_image": "refs/pratu.png"}
                    },
                )

            self.assertEqual(observed["routed_scene_ids"], ["scene_1"])
            self.assertTrue(observed["dialogue_audio_exists_during_render"])
            self.assertEqual(observed["dialogue"][0]["text"], "कसा आहेस?")
            self.assertEqual(result["render"]["provider"], "hybrid_scene_router")
            self.assertEqual(result["audio_status"], "dialogue_rendered_muxed")

    def test_dialogue_configuration_fails_before_render(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            plan, backgrounds, rigs = _fixture(root)
            provider = FakeProvider(root / "episode.mp4")
            with self.assertRaisesRegex(AnimeProductionError, "synthesizer callable"):
                AnimeProductionJob(provider=provider).run(
                    plan,
                    assets_dir=root,
                    scene_backgrounds=backgrounds,
                    character_rigs=rigs,
                    output_file=root / "episode.mp4",
                    dialogue=[{
                        "character_id": "pratu", "language": "mr", "text": "नमस्कार",
                    }],
                    voice_profiles={"pratu": "satvik"},
                )
            self.assertFalse(provider.called)


if __name__ == "__main__":
    unittest.main()
