"""Audio-driven talking-character video provider for ComfyUI.

The caller supplies a character reference image and an already-rendered dialogue
audio file. Both are staged into ComfyUI's shared input directory; no unsupported
/upload/image audio trick is used. Node IDs and input names are workflow-specific.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any


class ComfyUITalkingSceneError(RuntimeError):
    """Raised when a ComfyUI audio-driven talking-scene job fails."""


def _set_input(workflow: dict[str, Any], node_id: str, input_name: str, value: Any) -> None:
    node = workflow.get(str(node_id))
    if not isinstance(node, dict) or not isinstance(node.get("inputs"), dict):
        raise ComfyUITalkingSceneError(f"workflow node {node_id!r} or inputs are missing")
    if input_name not in node["inputs"]:
        raise ComfyUITalkingSceneError(
            f"workflow node {node_id!r} has no input named {input_name!r}"
        )
    node["inputs"][input_name] = value


def _stage_input(source: str | Path, input_dir: Path, *, kind: str) -> str:
    path = Path(source).expanduser().resolve()
    if not path.is_file():
        raise ComfyUITalkingSceneError(f"{kind} file not found: {path}")
    allowed = {
        "image": {".png", ".jpg", ".jpeg", ".webp"},
        "audio": {".wav", ".mp3", ".flac", ".ogg", ".m4a"},
    }
    if path.suffix.lower() not in allowed[kind]:
        raise ComfyUITalkingSceneError(f"unsupported {kind} file extension: {path.suffix}")
    input_dir.mkdir(parents=True, exist_ok=True)
    name = f"untraced_{kind}_{uuid.uuid4().hex}{path.suffix.lower()}"
    shutil.copy2(path, input_dir / name)
    return name


def _extract_media(entry: dict[str, Any], node_id: str) -> dict[str, str]:
    outputs = entry.get("outputs")
    node = outputs.get(str(node_id)) if isinstance(outputs, dict) else None
    if not isinstance(node, dict):
        raise ComfyUITalkingSceneError(f"talking-scene output node {node_id!r} has no output")
    for key in ("gifs", "videos", "images"):
        for item in node.get(key, []) if isinstance(node.get(key), list) else []:
            if isinstance(item, dict) and item.get("filename"):
                return {
                    "filename": str(item["filename"]),
                    "subfolder": str(item.get("subfolder", "")),
                    "type": str(item.get("type", "output")),
                }
    raise ComfyUITalkingSceneError("ComfyUI talking workflow produced no downloadable media")


class ComfyUITalkingSceneProvider:
    """Run a configurable EchoMimic/SadTalker-style audio-driven workflow."""

    def __init__(
        self,
        *,
        server_url: str,
        workflow_file: str | Path,
        input_dir: str | Path,
        node_ids: dict[str, str],
        output_node_id: str,
        image_input: str = "image",
        audio_input: str = "audio",
        prompt_input: str = "text",
        positive_prompt: str | None = None,
        timeout_seconds: int = 1800,
        poll_interval_seconds: float = 2.0,
    ) -> None:
        self.server_url = server_url.rstrip("/")
        if not self.server_url.startswith(("http://", "https://")):
            raise ComfyUITalkingSceneError("server_url must use http:// or https://")
        self.workflow_file = Path(workflow_file).expanduser().resolve()
        self.input_dir = Path(input_dir).expanduser().resolve()
        self.node_ids = dict(node_ids)
        if not {"reference_image", "audio_input"}.issubset(self.node_ids):
            raise ComfyUITalkingSceneError(
                "node_ids must map reference_image and audio_input"
            )
        self.output_node_id = str(output_node_id)
        if not self.output_node_id:
            raise ComfyUITalkingSceneError("output_node_id is required")
        if isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, int) or timeout_seconds < 1:
            raise ComfyUITalkingSceneError("timeout_seconds must be a positive integer")
        if poll_interval_seconds <= 0:
            raise ComfyUITalkingSceneError("poll_interval_seconds must be positive")
        self.timeout_seconds = timeout_seconds
        self.poll_interval_seconds = float(poll_interval_seconds)
        self.image_input = image_input
        self.audio_input = audio_input
        self.prompt_input = prompt_input
        self.positive_prompt = positive_prompt

    def _request_json(self, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            f"{self.server_url}{path}",
            data=data,
            headers={"Content-Type": "application/json"} if data is not None else {},
            method="POST" if data is not None else "GET",
        )
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                result = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise ComfyUITalkingSceneError(f"ComfyUI request failed at {path}: {exc}") from exc
        if not isinstance(result, dict):
            raise ComfyUITalkingSceneError(f"ComfyUI returned invalid JSON at {path}")
        return result

    def _wait(self, prompt_id: str) -> dict[str, Any]:
        deadline = time.monotonic() + self.timeout_seconds
        while time.monotonic() < deadline:
            history = self._request_json(f"/history/{urllib.parse.quote(prompt_id)}")
            entry = history.get(prompt_id)
            if isinstance(entry, dict):
                status = entry.get("status", {})
                status_text = str(status.get("status_str", "")).lower() if isinstance(status, dict) else ""
                if status_text in {"error", "failed"}:
                    raise ComfyUITalkingSceneError(f"ComfyUI talking workflow failed: {status}")
                if isinstance(entry.get("outputs"), dict) and entry["outputs"]:
                    return entry
            time.sleep(self.poll_interval_seconds)
        raise ComfyUITalkingSceneError(
            f"ComfyUI talking job {prompt_id} timed out after {self.timeout_seconds}s"
        )

    def generate(
        self,
        *,
        reference_image: str | Path,
        audio_file: str | Path,
        output_file: str | Path,
        scene_prompt: str = "",
    ) -> dict[str, Any]:
        """Create a talking clip from one character image and one audio track."""
        try:
            workflow = json.loads(self.workflow_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ComfyUITalkingSceneError(f"cannot read API workflow: {exc}") from exc
        if not isinstance(workflow, dict) or not workflow:
            raise ComfyUITalkingSceneError("API workflow must be a non-empty object")

        image_name = _stage_input(reference_image, self.input_dir, kind="image")
        audio_name = _stage_input(audio_file, self.input_dir, kind="audio")
        _set_input(workflow, self.node_ids["reference_image"], self.image_input, image_name)
        _set_input(workflow, self.node_ids["audio_input"], self.audio_input, audio_name)
        if "positive_prompt" in self.node_ids and (scene_prompt or self.positive_prompt):
            _set_input(
                workflow,
                self.node_ids["positive_prompt"],
                self.prompt_input,
                scene_prompt or self.positive_prompt or "",
            )
        output = workflow.get(self.output_node_id)
        if not isinstance(output, dict) or not isinstance(output.get("inputs"), dict):
            raise ComfyUITalkingSceneError(f"output node {self.output_node_id!r} is missing")

        queued = self._request_json(
            "/prompt", {"prompt": workflow, "client_id": f"untraced-{uuid.uuid4()}"}
        )
        prompt_id = queued.get("prompt_id")
        if not prompt_id:
            raise ComfyUITalkingSceneError(f"ComfyUI did not return prompt_id: {queued}")
        entry = self._wait(str(prompt_id))
        media = _extract_media(entry, self.output_node_id)
        query = urllib.parse.urlencode(media)
        request = urllib.request.Request(f"{self.server_url}/view?{query}")
        try:
            with urllib.request.urlopen(request, timeout=180) as response:
                payload = response.read()
        except urllib.error.URLError as exc:
            raise ComfyUITalkingSceneError(f"could not download talking clip: {exc}") from exc
        if not payload:
            raise ComfyUITalkingSceneError("ComfyUI returned an empty talking clip")

        target = Path(output_file).expanduser().resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        raw = target.with_name(f".{target.stem}.comfyui-raw{Path(media['filename']).suffix or '.mp4'}")
        raw.write_bytes(payload)
        try:
            ffmpeg = shutil.which("ffmpeg")
            if ffmpeg is None:
                raise ComfyUITalkingSceneError("ffmpeg is required to normalize the talking clip")
            subprocess.run(
                [
                    ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(raw),
                    "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(target),
                ],
                check=True, capture_output=True, text=True,
            )
        except subprocess.CalledProcessError as exc:
            detail = (exc.stderr or exc.stdout or str(exc)).strip()
            raise ComfyUITalkingSceneError(f"FFmpeg encode failed: {detail}") from exc
        finally:
            raw.unlink(missing_ok=True)
        if not target.is_file() or target.stat().st_size <= 0:
            raise ComfyUITalkingSceneError("talking-scene render did not create a final MP4")
        return {
            "status": "completed",
            "provider": "comfyui_audio_driven",
            "prompt_id": str(prompt_id),
            "reference_image_input": image_name,
            "audio_input": audio_name,
            "source_media": media,
            "output_file": str(target),
            "lip_sync_quality_review": "required",
        }
