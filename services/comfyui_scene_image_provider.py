"""Authenticated, zero-paid ComfyUI scene-keyframe provider.

The caller supplies an API-format workflow with placeholders:
  __UNTRACED_PROMPT__
  __UNTRACED_OUTPUT_PREFIX__
  __UNTRACED_CHARACTER_REF_1__
  __UNTRACED_CHARACTER_REF_WEIGHT__

The GPU queue worker combines up to four canonical character references into one
contact sheet. The workflow must route that image and weight placeholder into
its IP-Adapter/reference-conditioning node and save at least one image. No
hosted/paid fallback is provided.
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any


class ComfyUISceneImageError(RuntimeError):
    pass


class ComfyUISceneImageProvider:
    name = "comfyui_scene_image"
    cost_class = "self_hosted_open_source"

    def __init__(self, base_url: str, workflow_file: str, api_token: str,
                 timeout_seconds: int = 900, poll_interval: float = 2.0) -> None:
        self.base_url = str(base_url).rstrip("/")
        self.workflow_file = Path(workflow_file).expanduser()
        self.api_token = str(api_token).strip()
        self.timeout_seconds = int(timeout_seconds)
        self.poll_interval = float(poll_interval)
        parsed = urllib.parse.urlparse(self.base_url)
        if (parsed.scheme != "https" and parsed.hostname not in {"localhost", "127.0.0.1"}
                or not parsed.netloc or parsed.username or parsed.password
                or parsed.query or parsed.fragment):
            raise ValueError("ComfyUI URL must be HTTPS (HTTP is allowed only for localhost), without embedded credentials/query.")
        if not self.api_token:
            raise ValueError("A dedicated ComfyUI API token is required; do not expose an unauthenticated endpoint.")
        if self.timeout_seconds < 1 or self.poll_interval <= 0:
            raise ValueError("timeout_seconds and poll_interval must be positive.")

    @staticmethod
    def _replace(value: Any, replacements: dict[str, Any]) -> Any:
        if isinstance(value, dict):
            return {k: ComfyUISceneImageProvider._replace(v, replacements) for k, v in value.items()}
        if isinstance(value, list):
            return [ComfyUISceneImageProvider._replace(v, replacements) for v in value]
        if isinstance(value, str):
            return replacements.get(value, value)
        return value

    def _request(self, path: str, data: bytes | None = None,
                 content_type: str = "application/json") -> bytes:
        request = urllib.request.Request(
            self.base_url + path, data=data,
            headers={"Content-Type": content_type, "Authorization": "Bearer " + self.api_token},
            method="POST" if data is not None else "GET",
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.read()
        except (urllib.error.URLError, TimeoutError) as exc:
            raise ComfyUISceneImageError("Authenticated ComfyUI request failed.") from exc

    @staticmethod
    def _image_mime(data: bytes) -> str | None:
        if data.startswith(b"\x89PNG\r\n\x1a\n"):
            return "image/png"
        if data.startswith(b"\xff\xd8\xff"):
            return "image/jpeg"
        if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            return "image/webp"
        return None

    def _upload_reference(self, image: Path) -> str:
        content = image.read_bytes()
        mime = self._image_mime(content)
        if mime is None:
            raise ValueError("Character references must contain valid PNG, JPEG or WEBP image bytes.")
        # Never interpolate a user-controlled path into a multipart header.
        safe_filename = "untraced_character_reference." + {
            "image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"
        }[mime]
        boundary = "----UNTRACEDSceneImageBoundary"
        body = (
            f'--{boundary}\r\nContent-Disposition: form-data; name="image"; filename="{safe_filename}"\r\n'
            f"Content-Type: {mime}\r\n\r\n"
        ).encode() + content + f"\r\n--{boundary}--\r\n".encode()
        result = json.loads(self._request("/upload/image", body, f"multipart/form-data; boundary={boundary}"))
        name = result.get("name")
        if not isinstance(name, str) or not name:
            raise ComfyUISceneImageError("ComfyUI reference upload returned no filename.")
        return name

    def generate(self, scene: dict[str, Any], character_reference_files: list[str],
                 output_file: str) -> dict[str, Any]:
        prompt = str(scene.get("image_prompt") or scene.get("prompt") or "").strip()
        if not prompt:
            raise ValueError("A non-empty approved scene image prompt is required.")
        if len(character_reference_files) > 4:
            raise ValueError("At most four locked character references are supported per scene.")
        refs = [Path(p).expanduser().resolve() for p in character_reference_files]
        for ref in refs:
            if not ref.is_file():
                raise FileNotFoundError(f"Character reference not found: {ref}")
        if not self.workflow_file.is_file():
            raise FileNotFoundError(f"ComfyUI API workflow not found: {self.workflow_file}")
        try:
            workflow = json.loads(self.workflow_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ComfyUISceneImageError("Could not read ComfyUI API workflow JSON.") from exc
        if not isinstance(workflow, dict) or not workflow:
            raise ValueError("ComfyUI API workflow must be a non-empty object.")
        scene_token = re.sub(r"[^A-Za-z0-9_-]+", "_", str(scene.get("scene", "keyframe"))).strip("_")[:48] or "keyframe"
        replacements = {
            "__UNTRACED_PROMPT__": prompt,
            "__UNTRACED_OUTPUT_PREFIX__": "untraced_scene_" + scene_token,
        }
        workflow_source = json.dumps(workflow)
        for index in range(1, len(refs) + 1):
            placeholder = f"__UNTRACED_CHARACTER_REF_{index}__"
            if placeholder not in workflow_source:
                raise ComfyUISceneImageError(
                    "ComfyUI API workflow is missing the reference-conditioning placeholder "
                    + placeholder + "; refusing to generate a character-unlocked scene."
                )
        if refs and "__UNTRACED_CHARACTER_REF_WEIGHT__" not in workflow_source:
            raise ComfyUISceneImageError(
                "ComfyUI API workflow must map __UNTRACED_CHARACTER_REF_WEIGHT__ to its IP-Adapter weight input."
            )
        reference_weight = float(scene.get("character_reference_weight", 0.65 if refs else 0.0))
        if not 0.0 <= reference_weight <= 1.5:
            raise ValueError("character_reference_weight must be between 0 and 1.5.")
        replacements["__UNTRACED_CHARACTER_REF_WEIGHT__"] = reference_weight
        for index, ref in enumerate(refs, 1):
            replacements[f"__UNTRACED_CHARACTER_REF_{index}__"] = self._upload_reference(ref)
        api_workflow = self._replace(workflow, replacements)
        serialized_workflow = json.dumps(api_workflow)
        unresolved = re.findall(r"__UNTRACED_[A-Z0-9_]+__", serialized_workflow)
        if unresolved:
            raise ComfyUISceneImageError(
                "ComfyUI workflow contains unresolved UNTRACED placeholders: "
                + ", ".join(sorted(set(unresolved)))
            )
        queued = json.loads(self._request("/prompt", json.dumps({"prompt": api_workflow}).encode()))
        prompt_id = queued.get("prompt_id")
        if not isinstance(prompt_id, str) or not prompt_id:
            raise ComfyUISceneImageError("ComfyUI did not return a prompt_id.")
        deadline = time.monotonic() + self.timeout_seconds
        while time.monotonic() < deadline:
            history = json.loads(self._request("/history/" + urllib.parse.quote(prompt_id, safe="")))
            record = history.get(prompt_id, {})
            if record.get("status", {}).get("status_str") == "error":
                raise ComfyUISceneImageError("ComfyUI scene workflow execution failed.")
            candidates = []
            for node in record.get("outputs", {}).values():
                if isinstance(node, dict):
                    candidates.extend(node.get("images", []))
            if candidates:
                item = candidates[0]
                filename = item.get("filename")
                if not isinstance(filename, str) or not filename:
                    raise ComfyUISceneImageError("ComfyUI image output has no filename.")
                query = urllib.parse.urlencode({
                    "filename": filename, "subfolder": item.get("subfolder", ""),
                    "type": item.get("type", "output"),
                })
                content = self._request("/view?" + query)
                if len(content) < 8192 or self._image_mime(content) is None:
                    raise ComfyUISceneImageError("ComfyUI returned an empty, truncated or unsupported scene image.")
                target = Path(output_file).expanduser().resolve()
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content)
                return {
                    "provider": self.name, "cost_class": self.cost_class,
                    "paid_services": False, "status": "generated_unreviewed",
                    "image_path": str(target), "bytes": target.stat().st_size,
                    "prompt_id": prompt_id, "scene": scene.get("scene"),
                    "visual_qc": "not_performed",
                }
            time.sleep(self.poll_interval)
        raise ComfyUISceneImageError(f"ComfyUI scene generation timed out after {self.timeout_seconds}s.")
