import unittest

from scripts.build_comfyui_scene_workflow import (
    WorkflowBuildError, build_workflow,
)


def node(required):
    return {"input": {"required": required}}


def schema():
    return {
        "CheckpointLoaderSimple": node({"ckpt_name": [["anime_sdxl.safetensors"]]}),
        "CLIPTextEncode": node({"text": ["text", {}], "clip": ["CLIP", {}]}),
        "EmptyLatentImage": node({"width": ["INT", {}], "height": ["INT", {}],
                                  "batch_size": ["INT", {}]}),
        "KSampler": node({key: ["input", {}] for key in (
            "model", "positive", "negative", "latent_image", "seed", "steps",
            "cfg", "sampler_name", "scheduler", "denoise")}),
        "VAEDecode": node({"samples": ["LATENT", {}], "vae": ["VAE", {}]}),
        "SaveImage": node({"images": ["IMAGE", {}], "filename_prefix": ["STRING", {}]}),
        "LoadImage": node({"image": ["COMBO", {}]}),
        "IPAdapterUnifiedLoader": node({
            "model": ["MODEL", {}],
            "preset": [["LIGHT - SD1.5 only (low strength)", "STANDARD (medium strength)",
                        "VIT-G (medium strength)", "PLUS (high strength)", "PLUS FACE (portraits)"], {}],
        }),
        "IPAdapterAdvanced": node({
            "model": ["MODEL", {}], "ipadapter": ["IPADAPTER", {}],
            "image": ["IMAGE", {}], "weight": ["FLOAT", {}],
            "weight_type": [["linear", "ease in"], {}],
            "combine_embeds": [["concat", "average"], {}],
            "start_at": ["FLOAT", {}], "end_at": ["FLOAT", {}],
            "embeds_scaling": [["V only", "K+V"], {}],
        }),
    }


class WorkflowBuilderTests(unittest.TestCase):
    def test_builds_identity_conditioned_portrait_graph(self):
        workflow = build_workflow(schema(), "anime_sdxl.safetensors")
        self.assertEqual(workflow["6"]["inputs"]["image"], "__UNTRACED_CHARACTER_REF_1__")
        self.assertEqual(workflow["7"]["class_type"], "IPAdapterAdvanced")
        self.assertEqual(workflow["7"]["inputs"]["model"], ["5", 0])
        self.assertEqual(workflow["7"]["inputs"]["ipadapter"], ["5", 1])
        self.assertEqual(workflow["7"]["inputs"]["weight"], "__UNTRACED_CHARACTER_REF_WEIGHT__")
        self.assertEqual(workflow["8"]["inputs"]["model"], ["7", 0])
        self.assertEqual(workflow["4"]["inputs"]["width"], 576)
        self.assertEqual(workflow["4"]["inputs"]["height"], 1024)
        self.assertEqual(workflow["10"]["inputs"]["filename_prefix"], "__UNTRACED_OUTPUT_PREFIX__")

    def test_fails_closed_when_ipadapter_nodes_are_missing(self):
        data = schema()
        del data["IPAdapterAdvanced"]
        with self.assertRaisesRegex(WorkflowBuildError, "IPAdapterAdvanced"):
            build_workflow(data, "anime_sdxl.safetensors")

    def test_rejects_non_sdxl_checkpoint_not_exposed_by_comfyui(self):
        with self.assertRaisesRegex(WorkflowBuildError, "not listed"):
            build_workflow(schema(), "sd15_checkpoint.safetensors")

    def test_rejects_missing_reference_weight_input(self):
        data = schema()
        del data["IPAdapterAdvanced"]["input"]["required"]["weight"]
        with self.assertRaisesRegex(WorkflowBuildError, "weight"):
            build_workflow(data, "anime_sdxl.safetensors")


if __name__ == "__main__":
    unittest.main()
