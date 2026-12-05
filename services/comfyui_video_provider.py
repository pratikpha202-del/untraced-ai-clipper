"""Zero-paid ComfyUI image-to-video adapter.

Uses a user-operated ComfyUI instance and an already-installed open model/workflow.
No package installation, hosted inference, billing, credits, or paid fallback.
The workflow must be exported in ComfyUI API format and contain the three
literal placeholders documented below.
"""
from __future__ import annotations

import json
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any


class ComfyUIVideoProviderError(RuntimeError):
    pass


class ComfyUIVideoProvider:
    name = "comfyui_local"
    cost_class = "self_hosted_open_source"

    def __init__(self, base_url: str, workflow_file: str, timeout_seconds: int = 1800,
                 poll_interval: float = 2.0) -> None:
        self.base_url = str(base_url).rstrip("/")
        self.workflow_file = Path(workflow_file).expanduser()
        self.timeout_seconds = int(timeout_seconds)
        self.poll_interval = float(poll_interval)
        parsed = urllib.parse.urlparse(self.base_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc or parsed.username or parsed.password:
            raise ValueError("ComfyUI base_url must be an http(s) URL without embedded credentials.")
        if self.timeout_seconds < 1 or self.poll_interval <= 0:
            raise ValueError("timeout_seconds and poll_interval must be positive.")

    def availability(self) -> dict[str, Any]:
        return {
            "provider": self.name,
            "cost_class": self.cost_class,
            "paid_services": False,
            "requires_user_hosted_comfyui": True,
            "requires_installed_open_model": True,
            "workflow_exists": self.workflow_file.is_file(),
        }

    @staticmethod
    def _replace(value: Any, replacements: dict[str, str]) -> Any:
        if isinstance(value, dict):
            return {key: ComfyUIVideoProvider._replace(item, replacements) for key, item in value.items()}
        if isinstance(value, list):
            return [ComfyUIVideoProvider._replace(item, replacements) for item in value]
        if isinstance(value, str):
            return replacements.get(value, value)
        return value

    def _request(self, path: str, data: bytes | None = None,
                 content_type: str = "application/json") -> bytes:
        request = urllib.request.Request(
            self.base_url + path, data=data,
            headers={"Content-Type": content_type}, method="POST" if data is not None else "GET",
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.read()
        except (urllib.error.URLError, TimeoutError) as exc:
            raise ComfyUIVideoProviderError(f"ComfyUI request failed: {exc}") from exc

    def _upload_image(self, image: Path) -> str:
        boundary = "----UNTRACEDComfyUIBoundary"
        payload = image.read_bytes()
        mime = "image/png" if image.suffix.lower() == ".png" else "image/jpeg"
        body = (
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"image\"; filename=\"{image.name}\"\r\n"
            f"Content-Type: {mime}\r\n\r\n"
        ).encode() + payload + f"\r\n--{boundary}--\r\n".encode()
        result = json.loads(self._request("/upload/image", body, f"multipart/form-data; boundary={boundary}"))
        name = result.get("name")
        if not name:
            raise ComfyUIVideoProviderError("ComfyUI image upload returned no filename.")
        return str(name)

    def generate(self, image_file: str, prompt: str, output_file: str) -> dict[str, Any]:
        image = Path(image_file).expanduser().resolve()
        target = Path(output_file).expanduser().resolve()
        if not image.is_file() or image.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"}:
            raise FileNotFoundError(f"Supported input image not found: {image}")
        if not prompt.strip():
            raise ValueError("A non-empty motion prompt is required.")
        if not self.workflow_file.is_file():
            raise FileNotFoundError(f"ComfyUI API workflow not found: {self.workflow_file}")
        try:
            workflow = json.loads(self.workflow_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ComfyUIVideoProviderError(f"Could not read ComfyUI API workflow: {exc}") from exc
        if not isinstance(workflow, dict):
            raise ValueError("ComfyUI API workflow must be a JSON object.")
        uploaded_name = self._upload_image(image)
        replacements = {
            "__UNTRACED_IMAGE__": uploaded_name,
            "__UNTRACED_PROMPT__": prompt.strip(),
            "__UNTRACED_OUTPUT_PREFIX__": "untraced_scene",
        }
        api_workflow = self._replace(workflow, replacements)
        serialized = json.dumps({"prompt": api_workflow}).encode()
        queued = json.loads(self._request("/prompt", serialized))
        prompt_id = queued.get("prompt_id")
        if not prompt_id:
            raise ComfyUIVideoProviderError(f"ComfyUI did not queue the workflow: {queued}")
        deadline = time.monotonic() + self.timeout_seconds
        while time.monotonic() < deadline:
            history = json.loads(self._request("/history/" + urllib.parse.quote(str(prompt_id), safe="")))
            record = history.get(str(prompt_id), {})
            if record.get("status", {}).get("status_str") == "error":
                raise ComfyUIVideoProviderError("ComfyUI workflow execution failed.")
            outputs = record.get("outputs", {})
            candidates = []
            for node in outputs.values():
                for kind in ("videos", "gifs"):
                    candidates.extend(node.get(kind, []) if isinstance(node, dict) else [])
            if candidates:
                item = candidates[0]
                filename = item.get("filename")
                if not filename:
                    raise ComfyUIVideoProviderError("ComfyUI video output has no filename.")
                query = urllib.parse.urlencode({
                    "filename": filename,
                    "subfolder": item.get("subfolder", ""),
                    "type": item.get("type", "output"),
                })
                content = self._request("/view?" + query)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content)
                if target.stat().st_size == 0:
                    target.unlink(missing_ok=True)
                    raise ComfyUIVideoProviderError("ComfyUI returned an empty video.")
                return {
                    "provider": self.name, "cost_class": self.cost_class,
                    "paid_services": False, "status": "completed",
                    "video_path": str(target), "bytes": target.stat().st_size,
                    "prompt_id": str(prompt_id),
                }
            time.sleep(self.poll_interval)
        raise ComfyUIVideoProviderError(
            f"ComfyUI workflow timed out after {self.timeout_seconds} seconds."
        )
