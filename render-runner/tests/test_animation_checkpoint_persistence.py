"""Tests for durable owned-animation checkpoint handoff."""
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from animation_checkpoint_client import persist_animation_checkpoint


class AnimationCheckpointPersistenceTests(unittest.TestCase):
    def test_persists_authored_animation_manifest_with_script_version(self):
        project = {
            "project_id": "project_1234567890123456",
            "owner_user_id": "123456789",
            "script_version": "a" * 64,
        }
        animation = {"scenes": [{"scene": 1, "sprites": []}]}
        assets = {"characters/mira/head.png": {"sha256": "b" * 64}}
        response = Mock()
        response.ok = True
        response.json.return_value = {"ok": True, "status": "ready", "scene_count": 1}
        with patch.dict(os.environ, {
            "UNTRACED_WORKER_URL": "https://worker.example",
            "RENDER_RUNNER_TOKEN": "render-token",
        }), patch("animation_checkpoint_client.requests.post", return_value=response) as post:
            persist_animation_checkpoint(project, animation, assets)
        self.assertEqual(post.call_args.args[0], "https://worker.example/internal/animation-checkpoint")
        payload = post.call_args.kwargs["json"]
        self.assertEqual(payload["script_version"], "a" * 64)
        self.assertEqual(payload["animation_project"], animation)
        self.assertEqual(payload["animation_drive_assets"], assets)

    def test_missing_script_version_fails_closed(self):
        with patch.dict(os.environ, {
            "UNTRACED_WORKER_URL": "https://worker.example",
            "RENDER_RUNNER_TOKEN": "render-token",
        }):
            with self.assertRaisesRegex(RuntimeError, "approved script version"):
                persist_animation_checkpoint({
                    "project_id": "project_1234567890123456", "owner_user_id": "123456789"
                }, {"scenes": [{"scene": 1}]}, {})

    def test_failed_worker_checkpoint_prevents_claiming_render_ready(self):
        response = Mock()
        response.ok = False
        response.status_code = 503
        response.json.return_value = {"error": "database_unavailable"}
        with patch.dict(os.environ, {
            "UNTRACED_WORKER_URL": "https://worker.example",
            "RENDER_RUNNER_TOKEN": "render-token",
        }), patch("animation_checkpoint_client.requests.post", return_value=response):
            with self.assertRaisesRegex(RuntimeError, "Animation checkpoint was not saved"):
                persist_animation_checkpoint({
                    "project_id": "project_1234567890123456",
                    "owner_user_id": "123456789", "script_version": "a" * 64,
                }, {"scenes": [{"scene": 1}]}, {})


if __name__ == "__main__":
    unittest.main()
