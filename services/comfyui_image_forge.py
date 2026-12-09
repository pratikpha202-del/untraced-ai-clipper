"""Self-hosted ComfyUI image-generation backend for UNTRACED.

This adapter replaces quota-metered hosted image APIs with a user-operated local
ComfyUI + licensed model workflow. It is a callable drop-in for the character
asset generator. It never silently falls back to a hosted provider.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any


class LocalImageForgeError(RuntimeError):
    """A local image-forge configuration, execution or output error."""


def _set_input(workflow: dict[str, Any], node_id: str, input_name: str, value: Any) -> None:
    node = workflow.get(str(node_id))
    if not isinstance(node, dict) or not isinstance(node.get("inputs"), dict):
        raise LocalImageForgeError(f"ComfyUI node {node_id!r} or inputs are missing")
    if input_name not in node["inputs"]:
        raise LocalImageForgeError(f"ComfyUI node {node_id!r} has no input {input_name!r}")
    node["inputs"][input_name] = value


def _output_image(entry: dict[str, Any], node_id: str) -> dict[str, str]:
    outputs = entry.get("outputs")
    node = outputs.get(str(node_id)) if isinstance(outputs, dict) else None
    if not isinstance(node, dict):
        raise LocalImageForgeError(f"ComfyUI output node {node_id!r} has no output")
    images = node.get("images")
    if not isinstance(images, list):
        raise LocalImageForgeError("ComfyUI output node did not return an image list")
    for item in images:
        if isinstance(item, dict) and item.get("filename"):
            return {
                "filename": str(item["filename"]),
                "subfolder": str(item.get("subfolder", "")),
                "type": str(item.get("type", "output")),
            }
    raise LocalImageForgeError("ComfyUI returned no downloadable image")


class ComfyUIImageForge:
    """Generate/cache one high-quality image using a local ComfyUI API workflow.

    Required node_ids: positive_prompt, negative_prompt. Optional: reference_image,
    seed. The reference node must accept an image filename in the ComfyUI input dir.
    Export the workflow with 'Save (API Format)' and map actual node/input names.
    """

    def __init__(
        self,
        *,
        server_url: str,
        workflow_file: str | Path,
        input_dir: str | Path,
        cache_dir: str | Path,
        node_ids: dict[str, str],
        output_node_id: str,
        positive_input: str = "text",
        negative_input: str = "text",
        reference_input: str = "image",
        seed_input: str = "seed",
        timeout_seconds: int = 3600,
        poll_interval_seconds: float = 2.0,
    ) -> None:
        self.server_url = str(server_url).rstrip("/")
        if not self.server_url.startswith(("http://", "https://")):
            raise LocalImageForgeError("server_url must use http:// or https://")
        self.workflow_file = Path(workflow_file).expanduser().resolve()
        self.input_dir = Path(input_dir).expanduser().resolve()
        self.cache_dir = Path(cache_dir).expanduser().resolve()
        self.node_ids = dict(node_ids)
        if not {"positive_prompt", "negative_prompt"}.issubset(self.node_ids):
            raise LocalImageForgeError("node_ids must map positive_prompt and negative_prompt")
        self.output_node_id = str(output_node_id)
        if not self.output_node_id:
            raise LocalImageForgeError("output_node_id is required")
        if isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, int) or timeout_seconds < 1:
            raise LocalImageForgeError("timeout_seconds must be a positive integer")
        if poll_interval_seconds <= 0:
            raise LocalImageForgeError("poll_interval_seconds must be positive")
        self.positive_input = positive_input
        self.negative_input = negative_input
        self.reference_input = reference_input
        self.seed_input = seed_input
        self.timeout_seconds = timeout_seconds
        self.poll_interval_seconds = float(poll_interval_seconds)

    def _request(self, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            self.server_url + path,
            data=data,
            headers={"Content-Type": "application/json"} if data is not None else {},
            method="POST" if data is not None else "GET",
        )
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                result = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise LocalImageForgeError(f"ComfyUI request failed at {path}: {exc}") from exc
        if not isinstance(result, dict):
            raise LocalImageForgeError(f"ComfyUI returned invalid JSON at {path}")
        return result

    def _wait(self, prompt_id: str) -> dict[str, Any]:
        deadline = time.monotonic() + self.timeout_seconds
        while time.monotonic() < deadline:
            history = self._request("/history/" + urllib.parse.quote(prompt_id))
            entry = history.get(prompt_id)
            if isinstance(entry, dict):
                status = entry.get("status") or {}
                state = str(status.get("status_str", "")).lower() if isinstance(status, dict) else ""
                if state in {"error", "failed"}:
                    raise LocalImageForgeError("ComfyUI workflow failed: " + str(status.get("messages", [])))
                if isinstance(entry.get("outputs"), dict) and entry["outputs"]:
                    return entry
            time.sleep(self.poll_interval_seconds)
        raise LocalImageForgeError(f"ComfyUI image job {prompt_id} timed out")

    @staticmethod
    def _stage_reference(reference: str | Path, input_dir: Path) -> str:
        source = Path(reference).expanduser().resolve()
        if not source.is_file():
            raise LocalImageForgeError(f"reference image does not exist: {source}")
        if source.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"}:
            raise LocalImageForgeError("reference image must be PNG, JPEG or WebP")
        input_dir.mkdir(parents=True, exist_ok=True)
        name = "untraced_reference_" + uuid.uuid4().hex + source.suffix.lower()
        shutil.copy2(source, input_dir / name)
        return name

    def __call__(self, *, prompt: str, reference_image: str | Path | None = None) -> bytes:
        positive = str(prompt or "").strip()
        if not positive or len(positive) > 12000:
            raise LocalImageForgeError("prompt must contain 1–12000 characters")
        try:
            workflow = json.loads(self.workflow_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise LocalImageForgeError(f"cannot read ComfyUI API workflow: {exc}") from exc
        if not isinstance(workflow, dict) or not workflow:
            raise LocalImageForgeError("ComfyUI API workflow must be a non-empty object")

        negative = (
            "low quality, low resolution, blurry, malformed anatomy, extra fingers, "
            "missing limbs, inconsistent face, inconsistent costume, text, watermark, "
            "logo, frame, collage, duplicate character"
        )
        reference_digest = ""
        if reference_image is not None:
            ref_path = Path(reference_image).expanduser().resolve()
            if not ref_path.is_file():
                raise LocalImageForgeError("canonical reference image is missing")
            reference_digest = hashlib.sha256(ref_path.read_bytes()).hexdigest()
        workflow_digest = hashlib.sha256(self.workflow_file.read_bytes()).hexdigest()
        cache_key = hashlib.sha256(
            (positive + "\\0" + negative + "\\0" + reference_digest + "\\0" + workflow_digest).encode("utf-8")
        ).hexdigest()
        cached = self.cache_dir / (cache_key + ".png")
        if cached.is_file() and cached.stat().st_size:
            cached_bytes = cached.read_bytes()
            if cached_bytes.startswith(bytes((137, 80, 78, 71, 13, 10, 26, 10))):
                return cached_bytes
            # A truncated/corrupt cache entry is never treated as a valid checkpoint.
            cached.unlink(missing_ok=True)

        _set_input(workflow, self.node_ids["positive_prompt"], self.positive_input, positive)
        _set_input(workflow, self.node_ids["negative_prompt"], self.negative_input, negative)
        if reference_image is not None:
            if "reference_image" not in self.node_ids:
                raise LocalImageForgeError("reference_image was supplied but workflow has no mapped reference_image node")
            staged = self._stage_reference(reference_image, self.input_dir)
            _set_input(workflow, self.node_ids["reference_image"], self.reference_input, staged)
        elif "reference_image" in self.node_ids:
            # Canonical character references are prompt-only. Bypass the IP-Adapter
            # branch entirely so its placeholder LoadImage node is never executed.
            reference_node_id = str(self.node_ids["reference_image"])
            for adapter_id, adapter in workflow.items():
                inputs = adapter.get("inputs") if isinstance(adapter, dict) else None
                if not isinstance(inputs, dict) or not any(
                    isinstance(value, list) and value and str(value[0]) == reference_node_id
                    for value in inputs.values()
                ):
                    continue
                adapter_model = inputs.get("model")
                if not isinstance(adapter_model, list) or not adapter_model:
                    continue
                source_model = adapter_model
                parent = workflow.get(str(adapter_model[0]))
                parent_inputs = parent.get("inputs") if isinstance(parent, dict) else None
                if isinstance(parent_inputs, dict) and isinstance(parent_inputs.get("model"), list):
                    source_model = parent_inputs["model"]
                for consumer in workflow.values():
                    consumer_inputs = consumer.get("inputs") if isinstance(consumer, dict) else None
                    if not isinstance(consumer_inputs, dict):
                        continue
                    model_link = consumer_inputs.get("model")
                    if isinstance(model_link, list) and model_link and str(model_link[0]) == str(adapter_id):
                        consumer_inputs["model"] = source_model
        if "seed" in self.node_ids:
            _set_input(workflow, self.node_ids["seed"], self.seed_input, int(cache_key[:15], 16))
        queued = self._request("/prompt", {"prompt": workflow, "client_id": "untraced-image-forge"})
        prompt_id = queued.get("prompt_id")
        if not prompt_id:
            raise LocalImageForgeError("ComfyUI did not return prompt_id: " + str(queued))
        entry = self._wait(str(prompt_id))
        media = _output_image(entry, self.output_node_id)
        query = urllib.parse.urlencode(media)
        request = urllib.request.Request(self.server_url + "/view?" + query)
        try:
            with urllib.request.urlopen(request, timeout=180) as response:
                image_bytes = response.read()
        except urllib.error.URLError as exc:
            raise LocalImageForgeError(f"could not download ComfyUI image: {exc}") from exc
        if not image_bytes or not image_bytes.startswith(bytes((137, 80, 78, 71, 13, 10, 26, 10))):
            raise LocalImageForgeError("ComfyUI output is empty or not a PNG")
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        temporary = cached.with_suffix(".tmp")
        temporary.write_bytes(image_bytes)
        temporary.replace(cached)
        return image_bytes
