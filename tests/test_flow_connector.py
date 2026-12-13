import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.flow_connector import (
    read_manifest, _image_files, _ensure_flow_characters, _requested_ratios, _variant_filename,
    _scene_flow_characters, _flow_character_name, run_scene,
)


class FlowConnectorTests(unittest.TestCase):
    def test_read_manifest_requires_valid_project_and_scenes(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "project.json"
            path.write_text(json.dumps({
                "project_id": "test-project",
                "scenes": [{"scene": 1, "filename": "scene_001.png", "prompt": "a scene"}],
            }), encoding="utf-8")
            result = read_manifest(path)
            self.assertEqual(result["project_id"], "test-project")

    def test_read_manifest_defaults_to_vertical_reels_ratio(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "project.json"
            path.write_text(json.dumps({
                "project_id": "test-project",
                "scenes": [{"scene": 1, "filename": "scene_001.png", "prompt": "a scene"}],
            }), encoding="utf-8")
            result = read_manifest(path)
            self.assertEqual(_requested_ratios(result, result["scenes"][0]), ["9:16", "16:9"])

    def test_manifest_can_select_both_native_ratios(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "project.json"
            path.write_text(json.dumps({
                "project_id": "test-project", "aspect_ratios": ["9:16", "16:9"],
                "scenes": [{"scene": 1, "filename": "scene_001.png", "prompt": "a scene"}],
            }), encoding="utf-8")
            result = read_manifest(path)
            self.assertEqual(_requested_ratios(result, result["scenes"][0]), ["9:16", "16:9"])

    def test_variant_filename_keeps_original_and_separates_ratios(self):
        self.assertEqual(_variant_filename("scene_001.png", "9:16"), "scene_001_9x16.png")
        self.assertEqual(_variant_filename("scene_001.png", "16:9"), "scene_001_16x9.png")

    def test_read_manifest_rejects_unsupported_ratio(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "project.json"
            path.write_text(json.dumps({
                "project_id": "test-project", "aspect_ratio": "4:3",
                "scenes": [{"scene": 1, "filename": "scene_001.png", "prompt": "a scene"}],
            }), encoding="utf-8")
            with self.assertRaises(ValueError):
                read_manifest(path)

    def test_read_manifest_rejects_path_traversal_project_id(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "project.json"
            path.write_text(json.dumps({
                "project_id": "../outside",
                "scenes": [{"scene": 1, "filename": "scene_001.png", "prompt": "a scene"}],
            }), encoding="utf-8")
            with self.assertRaises(ValueError):
                read_manifest(path)

    def test_read_manifest_rejects_missing_prompt(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "project.json"
            path.write_text(json.dumps({
                "project_id": "test-project",
                "scenes": [{"scene": 1, "filename": "scene_001.png", "prompt": " "}],
            }), encoding="utf-8")
            with self.assertRaises(ValueError):
                read_manifest(path)


    def test_run_scene_passes_vertical_ratio_to_flow(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            captured = []
            def fake_run(command, **kwargs):
                captured.append(command)
                output = Path(command[command.index("--out") + 1])
                (output / "generated.png").write_bytes(b"png")
                class Result:
                    returncode = 0
                    stderr = ""
                    stdout = ""
                return Result()
            with patch("services.storage.storage_configured", return_value=True), \
                 patch("services.storage.upload_file"):
                run_scene(
                    {"scene": 1, "filename": "scene_001.png", "prompt": "anime scene"},
                    "test-project", root, "default", run=fake_run, aspect_ratio="9:16",
                )
            self.assertEqual(captured[0][captured[0].index("--ratio") + 1], "9:16")

    def test_run_scene_preserves_explicit_landscape_ratio(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            captured = []
            def fake_run(command, **kwargs):
                captured.append(command)
                output = Path(command[command.index("--out") + 1])
                (output / "generated.png").write_bytes(b"png")
                class Result:
                    returncode = 0
                    stderr = ""
                    stdout = ""
                return Result()
            with patch("services.storage.storage_configured", return_value=True), \
                 patch("services.storage.upload_file"):
                run_scene(
                    {"scene": 1, "filename": "scene_001.png", "prompt": "wide anime scene"},
                    "test-project", root, "default", run=fake_run, aspect_ratio="16:9",
                )
            self.assertEqual(captured[0][captured[0].index("--ratio") + 1], "16:9")


    def test_process_manifest_generates_both_native_variants_and_checkpoints_each(self):
        from tools.flow_connector import process_manifest
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            manifest = root / "project.json"
            manifest.write_text(json.dumps({
                "project_id": "test-project",
                "scenes": [{"scene": 1, "filename": "scene_001.png", "prompt": "anime scene"}],
            }), encoding="utf-8")
            generated = []
            def fake_run_scene(scene, project_id, image_root, profile, *args, **kwargs):
                ratio = kwargs["aspect_ratio"]
                generated.append(ratio)
                path = image_root / scene["filename"]
                path.write_bytes(b"image")
                return path, "projects/test-project/flow_images/" + path.name
            doctor = SimpleNamespace(returncode=0, stderr="", stdout="")
            with patch("services.storage.storage_configured", return_value=True), \
                 patch("services.storage.upload_file"), \
                 patch("tools.flow_connector.subprocess.run", return_value=doctor), \
                 patch("tools.flow_connector.run_scene", side_effect=fake_run_scene):
                result = process_manifest(manifest)
            saved = json.loads(manifest.read_text(encoding="utf-8"))
            self.assertEqual(generated, ["9:16", "16:9"])
            self.assertEqual(set(saved["scenes"][0]["image_variants"]), {"9:16", "16:9"})
            self.assertEqual(saved["scenes"][0]["status"], "uploaded")
            self.assertEqual(result["variants_uploaded"], 2)

    def test_legacy_landscape_image_is_preserved_and_only_missing_vertical_is_generated(self):
        from tools.flow_connector import process_manifest
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            manifest = root / "project.json"
            manifest.write_text(json.dumps({
                "project_id": "test-project",
                "scenes": [{
                    "scene": 1, "filename": "scene_001.png", "prompt": "anime scene",
                    "status": "uploaded", "image_key": "projects/test-project/scene_001.png",
                    "local_filename": "scene_001.png",
                }],
            }), encoding="utf-8")
            generated = []
            def fake_run_scene(scene, project_id, image_root, profile, *args, **kwargs):
                generated.append(kwargs["aspect_ratio"])
                path = image_root / scene["filename"]
                path.write_bytes(b"vertical")
                return path, "projects/test-project/flow_images/" + path.name
            doctor = SimpleNamespace(returncode=0, stderr="", stdout="")
            with patch("services.storage.storage_configured", return_value=True), \
                 patch("services.storage.upload_file"), \
                 patch("tools.flow_connector.subprocess.run", return_value=doctor), \
                 patch("tools.flow_connector.run_scene", side_effect=fake_run_scene):
                process_manifest(manifest)
            saved = json.loads(manifest.read_text(encoding="utf-8"))
            self.assertEqual(generated, ["9:16"])
            self.assertEqual(saved["scenes"][0]["image_variants"]["16:9"]["image_key"], "projects/test-project/scene_001.png")
            self.assertIn("9:16", saved["scenes"][0]["image_variants"])

    def test_image_files_only_returns_supported_images(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            (folder / "one.png").write_bytes(b"png")
            (folder / "metadata.json").write_text("{}")
            (folder / "two.webp").write_bytes(b"webp")
            self.assertEqual({p.name for p in _image_files(folder)}, {"one.png", "two.webp"})


if __name__ == "__main__":
    unittest.main()
