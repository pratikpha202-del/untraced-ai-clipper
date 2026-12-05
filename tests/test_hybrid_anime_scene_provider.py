"""Tests for the hybrid local/action and ComfyUI talking-scene router."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from services.hybrid_anime_scene_provider import (
    HybridAnimeSceneProvider,
    HybridSceneRoutingError,
)


class FakeLocalProvider:
    def __init__(self):
        self.calls = []

    def generate_from_scene_plan(self, plan, **kwargs):
        self.calls.append(plan["scenes"][0]["id"])
        Path(kwargs["output_file"]).write_bytes(b"local-clip")
        return {"provider": "fake-local", "status": "completed"}


class FakeTalkingProvider:
    def __init__(self):
        self.calls = []

    def generate(self, **kwargs):
        self.calls.append(kwargs)
        Path(kwargs["output_file"]).write_bytes(b"talking-clip")
        return {"provider": "fake-talker", "status": "completed"}


def _plan():
    return {
        "title": "Hybrid test",
        "aspect_ratio": "9:16",
        "scenes": [
            {"id": "wide", "duration_seconds": 4, "character_ids": ["pratu"]},
            {"id": "closeup", "duration_seconds": 4, "character_ids": ["pratu"],
             "action": "speaks"},
        ],
    }


class HybridSceneProviderTests(unittest.TestCase):
    def test_routes_only_configured_scene_and_keeps_scene_order(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "refs").mkdir()
            (root / "refs" / "pratu.png").write_bytes(b"reference")
            audio = root / "dialogue.wav"
            audio.write_bytes(b"dialogue")
            local = FakeLocalProvider()
            talker = FakeTalkingProvider()
            provider = HybridAnimeSceneProvider(
                local_provider=local,
                talking_scene_provider=talker,
                talking_scene_config={
                    "closeup": {
                        "reference_image": "refs/pratu.png",
                        "prompt": "preserve the 2D anime face",
                    }
                },
                assets_dir=root,
                dialogue_audio_file=audio,
                dialogue=[{
                    "character_id": "pratu", "language": "mr",
                    "text": "नमस्कार", "start_seconds": 4.5,
                }],
                fps=24,
            )

            def fake_ffmpeg(command, **kwargs):
                Path(command[-1]).write_bytes(b"fake-output")
                return None

            with patch("services.hybrid_anime_scene_provider.shutil.which", return_value="/usr/bin/ffmpeg"), patch(
                "services.hybrid_anime_scene_provider.subprocess.run", side_effect=fake_ffmpeg
            ):
                output = root / "episode.mp4"
                result = provider.generate_from_scene_plan(
                    _plan(),
                    assets_dir=str(root),
                    scene_backgrounds={"wide": "bg.jpg", "closeup": "bg.jpg"},
                    character_rigs={},
                    output_file=str(output),
                    fps=24,
                )

            self.assertEqual(local.calls, ["wide"])
            self.assertEqual(len(talker.calls), 1)
            self.assertEqual(talker.calls[0]["scene_prompt"], "preserve the 2D anime face")
            self.assertEqual(result["provider"], "hybrid_scene_router")
            self.assertEqual(result["talking_scene_count"], 1)
            self.assertEqual([item["scene_id"] for item in result["scenes"]], ["wide", "closeup"])
            self.assertTrue(output.is_file())

    def test_rejects_multi_character_talking_closeup(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "refs").mkdir()
            (root / "refs" / "pratu.png").write_bytes(b"reference")
            audio = root / "dialogue.wav"
            audio.write_bytes(b"dialogue")
            provider = HybridAnimeSceneProvider(
                local_provider=FakeLocalProvider(),
                talking_scene_provider=FakeTalkingProvider(),
                talking_scene_config={"closeup": {"reference_image": "refs/pratu.png"}},
                assets_dir=root,
                dialogue_audio_file=audio,
                dialogue=[{
                    "character_id": "pratu", "language": "mr",
                    "text": "नमस्कार", "start_seconds": 4.5,
                }],
                fps=24,
            )
            plan = _plan()
            plan["scenes"][1]["character_ids"] = ["pratu", "rutuja"]
            with self.assertRaisesRegex(HybridSceneRoutingError, "exactly one character"):
                provider.generate_from_scene_plan(
                    plan, assets_dir=str(root),
                    scene_backgrounds={"wide": "bg.jpg", "closeup": "bg.jpg"},
                    character_rigs={}, output_file=str(root / "episode.mp4"),
                )

    def test_rejects_reference_path_traversal(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            audio = root / "dialogue.wav"
            audio.write_bytes(b"dialogue")
            provider = HybridAnimeSceneProvider(
                local_provider=FakeLocalProvider(),
                talking_scene_provider=FakeTalkingProvider(),
                talking_scene_config={"closeup": {"reference_image": "../secret.png"}},
                assets_dir=root,
                dialogue_audio_file=audio,
                dialogue=[{
                    "character_id": "pratu", "language": "mr",
                    "text": "नमस्कार", "start_seconds": 4.5,
                }],
                fps=24,
            )
            with patch("services.hybrid_anime_scene_provider.shutil.which", return_value="/usr/bin/ffmpeg"):
                with self.assertRaisesRegex(HybridSceneRoutingError, "escapes"):
                    provider.generate_from_scene_plan(
                        _plan(), assets_dir=str(root),
                        scene_backgrounds={"wide": "bg.jpg", "closeup": "bg.jpg"},
                        character_rigs={}, output_file=str(root / "episode.mp4"),
                    )


if __name__ == "__main__":
    unittest.main()
