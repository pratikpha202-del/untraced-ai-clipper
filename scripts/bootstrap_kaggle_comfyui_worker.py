"""Bootstrap the free Kaggle T4 ComfyUI worker for UNTRACED.

Run from a Kaggle notebook after cloning the integrated feature branch. All model
weights and runtime files live under /kaggle/working and are temporary; durable
project checkpoints continue to be written by the authenticated Cloudflare/Drive
queue callbacks. No public ComfyUI port or paid provider is used.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Sequence

import requests


REPO_ROOT = Path(__file__).resolve().parents[1]
ROOT = Path(os.environ.get("UNTRACED_KAGGLE_ROOT", "/kaggle/working/UNTRACED"))
COMFY_DIR = ROOT / "ComfyUI"
MODEL_DIR = ROOT / "models"
OUTPUT_DIR = ROOT / "comfyui-output"
CACHE_DIR = ROOT / "comfyui-cache"
WORKFLOW_DIR = ROOT / "workflows"
LOG_DIR = ROOT / "logs"
QUEUE_BASE = os.environ.get(
    "UNTRACED_QUEUE_URL",
    "https://untraced-telegram-control.pratikpha202.workers.dev",
).rstrip("/")
PROJECT_ID = os.environ.get(
    "UNTRACED_PROJECT_ID",
    "20261206T043150Z-ik-adhuri-kahani-horor-story-492a5ae6",
)

ANIME_MODEL = "animagine-xl-4.0-opt.safetensors"
ANIME_URL = (
    "https://huggingface.co/cagliostrolab/animagine-xl-4.0/"
    "resolve/main/animagine-xl-4.0-opt.safetensors?download=true"
)
CLIP_VISION_NAME = "CLIP-ViT-H-14-laion2B-s32B-b79K.safetensors"
CLIP_VISION_URL = (
    "https://huggingface.co/h94/IP-Adapter/resolve/main/"
    "models/image_encoder/model.safetensors"
)
IPADAPTER_NAME = "ip-adapter-plus_sdxl_vit-h.safetensors"
IPADAPTER_URL = (
    "https://huggingface.co/h94/IP-Adapter/resolve/main/"
    "sdxl_models/ip-adapter-plus_sdxl_vit-h.safetensors"
)


def run(command: Sequence[str], *, cwd: Path | None = None) -> None:
    subprocess.run(list(command), cwd=str(cwd) if cwd else None, check=True)


def get_queue_token() -> str:
    token = os.environ.get("UNTRACED_COMFYUI_WORKER_TOKEN", "").strip()
    if not token:
        try:
            from kaggle_secrets import UserSecretsClient

            token = UserSecretsClient().get_secret("UNTRACED_COMFYUI_WORKER_TOKEN").strip()
        except Exception as exc:
            raise RuntimeError(
                "Add UNTRACED_COMFYUI_WORKER_TOKEN in Kaggle Secrets before running."
            ) from exc
    if len(token) < 32:
        raise RuntimeError("UNTRACED_COMFYUI_WORKER_TOKEN is missing or too short.")
    return token


def download_asset(url: str, target: Path, minimum_bytes: int) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_file() and target.stat().st_size >= minimum_bytes:
        print(f"REUSE MODEL: {target.name} ({target.stat().st_size:,} bytes)")
        return
    partial = target.with_name(target.name + ".partial")
    partial.unlink(missing_ok=True)
    expected = 0
    received = 0
    try:
        with requests.get(url, stream=True, timeout=(45, 300), allow_redirects=True) as response:
            response.raise_for_status()
            expected = int(response.headers.get("content-length") or 0)
            if expected and expected < minimum_bytes:
                raise RuntimeError(f"Unexpectedly small model response for {target.name}: {expected}")
            with partial.open("wb") as output:
                for chunk in response.iter_content(chunk_size=8 * 1024 * 1024):
                    if chunk:
                        output.write(chunk)
                        received += len(chunk)
                        if received and received % (512 * 1024 * 1024) < 8 * 1024 * 1024:
                            print(f"{target.name}: {received / (1024 ** 3):.2f} GiB", flush=True)
        if received < minimum_bytes:
            raise RuntimeError(f"Incomplete model download for {target.name}: {received} bytes")
        if expected and received != expected:
            raise RuntimeError(
                f"Model size mismatch for {target.name}: expected {expected}, received {received}"
            )
        os.replace(partial, target)
    except Exception:
        partial.unlink(missing_ok=True)
        raise


def ensure_repo() -> None:
    if (COMFY_DIR / "main.py").is_file():
        return
    COMFY_DIR.parent.mkdir(parents=True, exist_ok=True)
    run([
        "git", "clone", "--depth", "1",
        "https://github.com/comfyanonymous/ComfyUI.git", str(COMFY_DIR),
    ])


def ensure_ipadapter() -> None:
    custom_nodes = COMFY_DIR / "custom_nodes"
    custom_nodes.mkdir(parents=True, exist_ok=True)
    node_dir = custom_nodes / "ComfyUI_IPAdapter_plus"
    if not node_dir.is_dir():
        run([
            "git", "clone", "--depth", "1",
            "https://github.com/cubiq/ComfyUI_IPAdapter_plus.git", str(node_dir),
        ])
    requirements = node_dir / "requirements.txt"
    if requirements.is_file():
        run([sys.executable, "-m", "pip", "install", "-r", str(requirements)])


def wait_for_comfyui(process: subprocess.Popen, log_path: Path, timeout_seconds: int = 360) -> None:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        if process.poll() is not None:
            tail = log_path.read_text(encoding="utf-8", errors="replace")[-6000:]
            raise RuntimeError("ComfyUI exited during startup. Log tail:\n" + tail)
        try:
            response = requests.get("http://127.0.0.1:8188/system_stats", timeout=5)
            if response.ok:
                print("COMFYUI API: HEALTHY")
                return
        except requests.RequestException:
            pass
        time.sleep(2)
    raise TimeoutError("ComfyUI did not become healthy on 127.0.0.1:8188.")


def build_character_workflow(scene_workflow: dict) -> dict:
    """Create the character-asset graph and reject stale or incompatible node layouts."""
    expected_nodes = {
        "2": "CLIPTextEncode",
        "3": "CLIPTextEncode",
        "6": "LoadImage",
        "7": "IPAdapterAdvanced",
        "8": "KSampler",
        "10": "SaveImage",
    }
    for node_id, class_type in expected_nodes.items():
        if scene_workflow.get(node_id, {}).get("class_type") != class_type:
            raise RuntimeError(
                f"Character workflow node {node_id} must be {class_type}; rebuild the API workflow."
            )
    character_workflow = json.loads(json.dumps(scene_workflow))
    character_workflow["2"]["inputs"]["text"] = "__UNTRACED_PROMPT__"
    character_workflow["3"]["inputs"]["text"] = (
        "low quality, blurry, bad anatomy, extra fingers, malformed hands, "
        "duplicate face, text, watermark"
    )
    character_workflow["6"]["inputs"]["image"] = "untraced_character_reference.png"
    character_workflow["7"]["inputs"]["weight"] = 0.72
    character_workflow["8"]["inputs"]["seed"] = 424242
    character_workflow["10"]["inputs"]["filename_prefix"] = "untraced_character_asset"
    return character_workflow


def main() -> None:
    if not Path("/kaggle/working").is_dir():
        raise RuntimeError("This bootstrap is for Kaggle notebooks; /kaggle/working is missing.")
    import torch

    if not torch.cuda.is_available():
        raise RuntimeError("CUDA GPU is not available. Select a Kaggle GPU accelerator first.")
    gpu = torch.cuda.get_device_name(0)
    vram_gib = torch.cuda.get_device_properties(0).total_memory / (1024 ** 3)
    if vram_gib < 12:
        raise RuntimeError(f"GPU {gpu} has only {vram_gib:.1f} GiB VRAM; a 12+ GiB GPU is required.")
    free_gib = shutil.disk_usage("/kaggle/working").free / (1024 ** 3)
    if free_gib < 15:
        raise RuntimeError(
            f"Only {free_gib:.1f} GiB free in /kaggle/working; at least 15 GiB is required."
        )
    token = get_queue_token()
    print(f"GPU READY: {gpu} ({vram_gib:.1f} GiB VRAM)")
    print(f"WORKING DISK FREE: {free_gib:.1f} GiB")

    for folder in (MODEL_DIR, OUTPUT_DIR, CACHE_DIR, WORKFLOW_DIR, LOG_DIR):
        folder.mkdir(parents=True, exist_ok=True)

    checkpoint = MODEL_DIR / ANIME_MODEL
    clip_vision = MODEL_DIR / "clip_vision" / CLIP_VISION_NAME
    ipadapter = MODEL_DIR / "ipadapter" / IPADAPTER_NAME
    download_asset(ANIME_URL, checkpoint, 6_500_000_000)
    download_asset(CLIP_VISION_URL, clip_vision, 100_000_000)
    download_asset(IPADAPTER_URL, ipadapter, 100_000_000)

    ensure_repo()
    run([sys.executable, "-m", "pip", "install", "-r", str(COMFY_DIR / "requirements.txt")])
    ensure_ipadapter()

    for model_name, source in (
        ("checkpoints", MODEL_DIR),
        ("clip_vision", MODEL_DIR / "clip_vision"),
        ("ipadapter", MODEL_DIR / "ipadapter"),
    ):
        target = COMFY_DIR / "models" / model_name
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.is_symlink():
            if target.resolve() != source.resolve():
                raise RuntimeError(f"Refusing to replace unexpected model link: {target}")
        elif target.exists():
            if target.is_dir() and not any(target.iterdir()):
                target.rmdir()
                target.symlink_to(source, target_is_directory=True)
            else:
                raise RuntimeError(f"ComfyUI model directory already exists and is not managed: {target}")
        else:
            target.symlink_to(source, target_is_directory=True)

    # Install the local rig QC dependencies without printing or persisting secrets.
    run([
        sys.executable, "-m", "pip", "install", "--quiet",
        "Pillow", "transformers>=4.51.0", "accelerate", "bitsandbytes",
    ])

    comfy_log = LOG_DIR / "comfyui.log"
    comfy_handle = comfy_log.open("a", encoding="utf-8")
    comfy_process = subprocess.Popen(
        [
            sys.executable, "main.py", "--listen", "127.0.0.1", "--port", "8188",
            "--lowvram", "--output-directory", str(OUTPUT_DIR),
        ],
        cwd=str(COMFY_DIR), stdout=comfy_handle, stderr=subprocess.STDOUT,
    )
    wait_for_comfyui(comfy_process, comfy_log)

    workflow_file = WORKFLOW_DIR / "scene_image_api.json"
    builder = REPO_ROOT / "scripts" / "build_comfyui_scene_workflow.py"
    if not builder.is_file():
        raise RuntimeError("Integrated ComfyUI workflow builder is missing from this checkout.")
    run([
        sys.executable, str(builder), "--comfy-url", "http://127.0.0.1:8188",
        "--checkpoint", checkpoint.name, "--output", str(workflow_file),
    ])
    workflow = json.loads(workflow_file.read_text(encoding="utf-8"))
    for placeholder in (
        "__UNTRACED_PROMPT__", "__UNTRACED_OUTPUT_PREFIX__",
        "__UNTRACED_CHARACTER_REF_1__", "__UNTRACED_CHARACTER_REF_WEIGHT__",
    ):
        if placeholder not in json.dumps(workflow):
            raise RuntimeError(f"Generated API workflow is missing {placeholder}")

    # The scene worker consumes the scene workflow; the character image forge
    # needs a validated workflow copy with a concrete IP-Adapter weight.
    character_workflow = build_character_workflow(workflow)
    character_workflow_file = WORKFLOW_DIR / "character_asset_api.json"
    character_workflow_file.write_text(
        json.dumps(character_workflow, indent=2) + "\n", encoding="utf-8"
    )

    probe = requests.get(
        QUEUE_BASE + "/internal/comfyui/reference",
        headers={"Authorization": "Bearer " + token},
        timeout=20,
    )
    if probe.status_code == 401:
        raise RuntimeError("Queue token mismatch: Kaggle secret does not match the deployed worker secret.")
    if probe.status_code != 400 or "invalid_reference_request" not in probe.text:
        raise RuntimeError(
            f"Unexpected queue auth probe: HTTP {probe.status_code} {probe.text[:300]}"
        )

    worker_env = os.environ.copy()
    worker_env.update({
        "UNTRACED_QUEUE_URL": QUEUE_BASE,
        "UNTRACED_COMFYUI_WORKER_TOKEN": token,
        "RENDER_RUNNER_TOKEN": token,
        "COMFYUI_URL": "http://127.0.0.1:8188",
        "COMFYUI_API_TOKEN": "local-loopback-only",
        "COMFYUI_API_WORKFLOW": str(workflow_file),
        "UNTRACED_POLL_SECONDS": "5",
        "UNTRACED_PROJECT_ID": PROJECT_ID,
        "UNTRACED_MAX_JOBS": "0",
        "UNTRACED_TEST_MODE": "0",
        "UNTRACED_IMAGE_FORGE_MODE": "local_comfyui",
        "UNTRACED_COMFYUI_URL": "http://127.0.0.1:8188",
        "UNTRACED_COMFYUI_WORKFLOW": str(character_workflow_file),
        "UNTRACED_COMFYUI_INPUT_DIR": str(COMFY_DIR / "input"),
        "UNTRACED_COMFYUI_CACHE_DIR": str(CACHE_DIR / "character-assets"),
        "UNTRACED_COMFYUI_NODE_IDS": json.dumps({
            "positive_prompt": "2", "negative_prompt": "3",
            "reference_image": "6", "seed": "8",
        }),
        "UNTRACED_COMFYUI_OUTPUT_NODE": "10",
        "UNTRACED_LOCAL_VLM_MODEL": "Qwen/Qwen2.5-VL-3B-Instruct",
        "HF_HOME": str(ROOT / "huggingface-cache"),
        "TRANSFORMERS_CACHE": str(ROOT / "huggingface-cache" / "hub"),
    })
    worker_log = LOG_DIR / "comfyui-queue-worker.log"
    worker_handle = worker_log.open("a", encoding="utf-8")
    worker_process = subprocess.Popen(
        [sys.executable, "-m", "services.comfyui_queue_worker"],
        cwd=str(REPO_ROOT), env=worker_env,
        stdout=worker_handle, stderr=subprocess.STDOUT,
    )
    time.sleep(6)
    if worker_process.poll() is not None:
        tail = worker_log.read_text(encoding="utf-8", errors="replace")[-6000:]
        raise RuntimeError("Queue worker exited during startup. Log tail:\n" + tail)

    print("ANIME CHECKPOINT: READY")
    print("IP-ADAPTER + CLIP VISION: READY")
    print("REFERENCE-CONDITIONED 9:16 WORKFLOW: READY")
    print("QUEUE AUTH: PASS")
    print("LOCAL CHARACTER QC: QWEN2.5-VL 3B / 4-BIT")
    print("COMFYUI PID:", comfy_process.pid)
    print("QUEUE WORKER PID:", worker_process.pid)
    print("LOGS:", LOG_DIR)
    print("Keep this Kaggle session active. Runtime storage is temporary; project checkpoints remain on the authenticated Drive callback path.")


if __name__ == "__main__":
    main()
