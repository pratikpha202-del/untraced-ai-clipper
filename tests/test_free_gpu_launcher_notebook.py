import ast
import json
import unittest
from pathlib import Path


NOTEBOOK = Path("notebooks/UNTRACED_ComfyUI_Free_GPU_Launcher.ipynb")


class FreeGpuLauncherNotebookTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.notebook = json.loads(NOTEBOOK.read_text(encoding="utf-8"))
        cls.cells = cls.notebook.get("cells", [])
        cls.source = "\n".join(
            "".join(cell.get("source", [])) for cell in cls.cells
        )

    def test_notebook_format_and_code_cells_parse(self):
        self.assertEqual(self.notebook.get("nbformat"), 4)
        self.assertGreaterEqual(len(self.cells), 10)
        for index, cell in enumerate(self.cells):
            if cell.get("cell_type") == "code":
                with self.subTest(cell=cell.get("metadata", {}).get("id", index)):
                    ast.parse("".join(cell.get("source", [])))

    def test_official_anime_checkpoint_is_downloaded_and_size_checked(self):
        self.assertIn(
            "https://huggingface.co/cagliostrolab/animagine-xl-4.0/resolve/main/animagine-xl-4.0-opt.safetensors",
            self.source,
        )
        self.assertIn("CreativeML Open RAIL++-M", self.source)
        self.assertIn("6_500_000_000", self.source)
        self.assertIn("downloaded != total", self.source)
        self.assertIn("os.replace(partial, anime_model)", self.source)

    def test_reference_conditioning_and_private_queue_contract_remain(self):
        for required in (
            "ComfyUI_IPAdapter_plus",
            "ip-adapter-plus_sdxl_vit-h.safetensors",
            "CLIP-ViT-H-14-laion2B-s32B-b79K.safetensors",
            "__UNTRACED_CHARACTER_REF_1__",
            "UNTRACED_COMFYUI_WORKER_TOKEN",
            "127.0.0.1",
            "services.comfyui_queue_worker",
        ):
            with self.subTest(required=required):
                self.assertIn(required, self.source)

    def test_no_contradictory_manual_checkpoint_instructions(self):
        self.assertNotIn("This notebook intentionally does not download", self.source)
        self.assertNotIn("no checkpoint is downloaded", self.source.lower())
        self.assertIn("downloaded by the earlier Drive setup cell", self.source)


if __name__ == "__main__":
    unittest.main()
