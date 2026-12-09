import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.bootstrap_kaggle_comfyui_worker import (
    ANIME_MODEL,
    build_character_workflow,
    download_asset,
    get_queue_token,
)


class FakeResponse:
    def __init__(self, payload, content_length=None):
        self.payload = payload
        self.headers = {}
        if content_length is not None:
            self.headers["content-length"] = str(content_length)
        self.text = ""
        self.status_code = 200

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def raise_for_status(self):
        return None

    def iter_content(self, chunk_size):
        for offset in range(0, len(self.payload), max(1, chunk_size)):
            yield self.payload[offset:offset + chunk_size]


def valid_scene_workflow():
    return {
        "2": {"class_type": "CLIPTextEncode", "inputs": {"text": "__UNTRACED_PROMPT__"}},
        "3": {"class_type": "CLIPTextEncode", "inputs": {"text": "negative"}},
        "6": {"class_type": "LoadImage", "inputs": {"image": "__UNTRACED_CHARACTER_REF_1__"}},
        "7": {"class_type": "IPAdapterAdvanced", "inputs": {"weight": "__UNTRACED_CHARACTER_REF_WEIGHT__"}},
        "8": {"class_type": "KSampler", "inputs": {"seed": 1}},
        "10": {"class_type": "SaveImage", "inputs": {"filename_prefix": "__UNTRACED_OUTPUT_PREFIX__"}},
    }


class KaggleGpuBootstrapTests(unittest.TestCase):
    def test_character_workflow_has_concrete_reference_weight_and_expected_nodes(self):
        scene = valid_scene_workflow()
        character = build_character_workflow(scene)
        self.assertEqual(character["6"]["inputs"]["image"], "untraced_character_reference.png")
        self.assertEqual(character["7"]["inputs"]["weight"], 0.72)
        self.assertEqual(character["8"]["inputs"]["seed"], 424242)
        self.assertEqual(character["10"]["inputs"]["filename_prefix"], "untraced_character_asset")
        self.assertEqual(scene["7"]["inputs"]["weight"], "__UNTRACED_CHARACTER_REF_WEIGHT__")

    def test_character_workflow_rejects_stale_node_mapping(self):
        scene = valid_scene_workflow()
        scene["7"]["class_type"] = "UnknownNode"
        with self.assertRaisesRegex(RuntimeError, "node 7 must be IPAdapterAdvanced"):
            build_character_workflow(scene)

    def test_download_promotes_only_complete_model_file(self):
        payload = b"model-weights-payload"
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / ANIME_MODEL
            with patch(
                "scripts.bootstrap_kaggle_comfyui_worker.requests.get",
                return_value=FakeResponse(payload, len(payload)),
            ):
                download_asset("https://model.invalid/weights", target, len(payload))
            self.assertEqual(target.read_bytes(), payload)
            self.assertFalse(target.with_name(target.name + ".partial").exists())

    def test_download_rejects_content_length_mismatch_and_cleans_partial(self):
        payload = b"short-payload"
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "weights.safetensors"
            with patch(
                "scripts.bootstrap_kaggle_comfyui_worker.requests.get",
                return_value=FakeResponse(payload, len(payload) + 5),
            ):
                with self.assertRaisesRegex(RuntimeError, "size mismatch"):
                    download_asset("https://model.invalid/weights", target, 1)
            self.assertFalse(target.exists())
            self.assertFalse(target.with_name(target.name + ".partial").exists())

    def test_existing_complete_model_is_reused_without_network(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "weights.safetensors"
            target.write_bytes(b"already-downloaded")
            with patch("scripts.bootstrap_kaggle_comfyui_worker.requests.get") as get:
                download_asset("https://model.invalid/weights", target, 4)
            get.assert_not_called()

    def test_queue_secret_is_never_required_in_notebook_source(self):
        with patch.dict(os.environ, {"UNTRACED_COMFYUI_WORKER_TOKEN": "x" * 48}):
            self.assertEqual(get_queue_token(), "x" * 48)

    def test_kaggle_launcher_notebook_is_valid_and_runs_the_bootstrap(self):
        path = Path("notebooks/UNTRACED_Kaggle_Free_GPU_Launcher.ipynb")
        notebook = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(notebook.get("nbformat"), 4)
        source = "\\n".join(
            "".join(cell.get("source", [])) for cell in notebook.get("cells", [])
        )
        for required in (
            "/kaggle/working",
            "UNTRACED_COMFYUI_WORKER_TOKEN",
            "scripts/bootstrap_kaggle_comfyui_worker.py",
            "feat/gpu-aware-end-to-end-production",
        ):
            with self.subTest(required=required):
                self.assertIn(required, source)
        self.assertNotIn("print(QUEUE_TOKEN)", source)


if __name__ == "__main__":
    unittest.main()
