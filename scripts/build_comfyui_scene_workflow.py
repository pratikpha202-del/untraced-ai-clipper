"""Build a validated UNTRACED SDXL + IPAdapter Plus ComfyUI API workflow.

The builder introspects the live ComfyUI /object_info endpoint before emitting the
workflow, so it does not guess custom-node availability or model filenames.
"""
from __future__ import annotations

import argparse
import json
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any


class WorkflowBuildError(RuntimeError):
    pass


def fetch_object_info(base_url: str, timeout: int = 20) -> dict[str, Any]:
    request = urllib.request.Request(base_url.rstrip("/") + "/object_info")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise WorkflowBuildError("Could not read ComfyUI /object_info. Is ComfyUI running?") from exc
    if not isinstance(data, dict):
        raise WorkflowBuildError("ComfyUI /object_info returned an invalid schema.")
    return data


def _required(node_info: dict[str, Any], node_name: str, field: str) -> Any:
    try:
        return node_info[node_name]["input"]["required"][field]
    except (KeyError, TypeError) as exc:
        raise WorkflowBuildError(
            f"Installed ComfyUI node {node_name} does not expose required input {field!r}."
        ) from exc


def _choices(schema: Any) -> list[Any]:
    if isinstance(schema, (list, tuple)) and schema and isinstance(schema[0], list):
        return list(schema[0])
    return []


def build_workflow(object_info: dict[str, Any], checkpoint_name: str) -> dict[str, Any]:
    required_nodes = (
        "CheckpointLoaderSimple", "CLIPTextEncode", "EmptyLatentImage",
        "KSampler", "VAEDecode", "SaveImage", "LoadImage",
        "IPAdapterUnifiedLoader", "IPAdapterAdvanced",
    )
    missing = [name for name in required_nodes if name not in object_info]
    if missing:
        raise WorkflowBuildError(
            "Missing required ComfyUI nodes: " + ", ".join(missing)
            + ". Install/restart ComfyUI_IPAdapter_plus before building the workflow."
        )

    checkpoint_choices = _choices(_required(object_info, "CheckpointLoaderSimple", "ckpt_name"))
    if checkpoint_choices and checkpoint_name not in checkpoint_choices:
        raise WorkflowBuildError(
            f"Checkpoint {checkpoint_name!r} is not listed by ComfyUI. "
            "Restart ComfyUI after placing the SDXL checkpoint in models/checkpoints."
        )

    preset_choices = _choices(_required(object_info, "IPAdapterUnifiedLoader", "preset"))
    preset = "PLUS (high strength)"
    if preset_choices and preset not in preset_choices:
        raise WorkflowBuildError(
            "Installed IPAdapterUnifiedLoader does not offer the SDXL PLUS preset."
        )

    weight_choices = _choices(_required(object_info, "IPAdapterAdvanced", "weight_type"))
    weight_type = "linear"
    if weight_choices and weight_type not in weight_choices:
        weight_type = weight_choices[0]

    combine_choices = _choices(_required(object_info, "IPAdapterAdvanced", "combine_embeds"))
    combine = "concat"
    if combine_choices and combine not in combine_choices:
        combine = combine_choices[0]

    scaling_choices = _choices(_required(object_info, "IPAdapterAdvanced", "embeds_scaling"))
    scaling = "V only"
    if scaling_choices and scaling not in scaling_choices:
        scaling = scaling_choices[0]

    # Fail early if the node API differs from the inputs we map below.
    expected_inputs = {
        "CheckpointLoaderSimple": ("ckpt_name",),
        "CLIPTextEncode": ("text", "clip"),
        "EmptyLatentImage": ("width", "height", "batch_size"),
        "KSampler": ("model", "positive", "negative", "latent_image", "seed",
                     "steps", "cfg", "sampler_name", "scheduler", "denoise"),
        "VAEDecode": ("samples", "vae"),
        "SaveImage": ("images", "filename_prefix"),
        "LoadImage": ("image",),
        "IPAdapterUnifiedLoader": ("model", "preset"),
        "IPAdapterAdvanced": ("model", "ipadapter", "image", "weight",
                              "weight_type", "combine_embeds", "start_at",
                              "end_at", "embeds_scaling"),
    }
    for node_name, fields in expected_inputs.items():
        for field in fields:
            _required(object_info, node_name, field)

    return {
        "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": checkpoint_name}},
        "2": {"class_type": "CLIPTextEncode", "inputs": {
            "text": "__UNTRACED_PROMPT__", "clip": ["1", 1]}},
        "3": {"class_type": "CLIPTextEncode", "inputs": {
            "text": "low quality, blurry, bad anatomy, extra fingers, malformed hands, duplicate face, text, watermark",
            "clip": ["1", 1]}},
        "4": {"class_type": "EmptyLatentImage", "inputs": {
            "width": 576, "height": 1024, "batch_size": 1}},
        "5": {"class_type": "IPAdapterUnifiedLoader", "inputs": {
            "model": ["1", 0], "preset": preset}},
        "6": {"class_type": "LoadImage", "inputs": {
            "image": "__UNTRACED_CHARACTER_REF_1__"}},
        "7": {"class_type": "IPAdapterAdvanced", "inputs": {
            "model": ["5", 0], "ipadapter": ["5", 1], "image": ["6", 0],
            "weight": "__UNTRACED_CHARACTER_REF_WEIGHT__",
            "weight_type": weight_type, "combine_embeds": combine,
            "start_at": 0.0, "end_at": 1.0, "embeds_scaling": scaling}},
        "8": {"class_type": "KSampler", "inputs": {
            "model": ["7", 0], "positive": ["2", 0], "negative": ["3", 0],
            "latent_image": ["4", 0], "seed": 424242, "steps": 30,
            "cfg": 6.5, "sampler_name": "euler_ancestral",
            "scheduler": "normal", "denoise": 1.0}},
        "9": {"class_type": "VAEDecode", "inputs": {
            "samples": ["8", 0], "vae": ["1", 2]}},
        "10": {"class_type": "SaveImage", "inputs": {
            "images": ["9", 0], "filename_prefix": "__UNTRACED_OUTPUT_PREFIX__"}},
    }


def write_workflow(base_url: str, checkpoint_name: str, output: str) -> Path:
    info = fetch_object_info(base_url)
    workflow = build_workflow(info, checkpoint_name)
    target = Path(output).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(workflow, indent=2) + "\n", encoding="utf-8")
    return target


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--comfy-url", default="http://127.0.0.1:8188")
    parser.add_argument("--checkpoint", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    target = write_workflow(args.comfy_url, args.checkpoint, args.output)
    print("SCENE WORKFLOW: CREATED")
    print("WORKFLOW PATH:", target)
    print("REFERENCE CONDITIONING: IPAdapterUnifiedLoader + IPAdapterAdvanced")
    print("ASPECT RATIO: 9:16 (576x1024)")
    print("CHECKPOINT:", args.checkpoint)


if __name__ == "__main__":
    main()
