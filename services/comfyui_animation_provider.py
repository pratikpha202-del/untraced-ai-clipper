"""ComfyUI API video provider for the UNTRACED anime production runner.

Uses a user-exported ComfyUI API workflow JSON. It does not assume that example
node IDs or custom-node names are universal; callers map the relevant node IDs.
The local ComfyUI input directory must be writable by this process.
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


class ComfyUIProviderError(RuntimeError):
    """Raised when the ComfyUI workflow cannot be submitted or retrieved."""


def _set_node_input(
    workflow: dict[str, Any], node_id: str, input_name: str, value: Any
) -> None:
    node = workflow.get(str(node_id))
    if not isinstance(node, dict) or not isinstance(node.get("inputs"), dict):
        raise ComfyUIProviderError(f"workflow node {node_id!r} or its inputs are missing")
    if input_name not in node["inputs"]:
        raise ComfyUIProviderError(
            f"workflow node {node_id!r} has no input named {input_name!r}"
        )
    node["inputs"][input_name] = value


def _extract_output_file(history_entry: dict[str, Any], output_node_id: str) -> dict[str, str]:
    outputs = history_entry.get("outputs")
    node_output = outputs.get(str(output_node_id)) if isinstance(outputs, dict) else None
    if not isinstance(node_output, dict):
        raise ComfyUIProviderError(f"ComfyUI output node {output_node_id!r} has no output")
    for key in ("gifs", "videos", "images"):
        candidates = node_output.get(key)
        if isinstance(candidates, list):
            for item in candidates:
                if isinstance(item, dict) and item.get("filename"):
                    return {
                        "filename": str(item["filename"]),
                        "subfolder": str(item.get("subfolder", "")),
                        "type": str(item.get("type", "output")),
                    }
    raise ComfyUIProviderError(
        f"ComfyUI output node {output_node_id!r} did not expose a downloadable media file"
    )


class ComfyUIAnimationProvider:
    """Generate a video through ComfyUI's HTTP API and a saved API-format workflow."""

    def __init__(
        self,
        *,
        server_url: str,
        workflow_file: str | Path,
        input_dir: str | Path,
        node_ids: dict[str, str],
        output_node_id: str,
        positive_input: str = "text",
        negative_input: str = "text",
        pose_input: str = "video",
        output_fps_input: str = "frame_rate",
        timeout_seconds: int = 3600,
        poll_interval_seconds: float = 2.0,
        client_id: str | None = None,
        pose_video: str | Path | None = None,
    ) -> None:
        self.server_url = server_url.rstrip("/")
        if not self.server_url.startswith(("http://", "https://")):
            raise ComfyUIProviderError("server_url must use http:// or https://")
        self.workflow_file = Path(workflow_file).expanduser().resolve()
        self.input_dir = Path(input_dir).expanduser().resolve()
        self.node_ids = dict(node_ids)
        required = {"positive_prompt", "negative_prompt", "pose_video"}
        if not required.issubset(self.node_ids):
            raise ComfyUIProviderError(
                "node_ids must map positive_prompt, negative_prompt and pose_video"
            )
        self.output_node_id = str(output_node_id)
        if not self.output_node_id:
            raise ComfyUIProviderError("output_node_id is required")
        if isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, int) or timeout_seconds < 1:
            raise ComfyUIProviderError("timeout_seconds must be a positive integer")
        if poll_interval_seconds <= 0:
            raise ComfyUIProviderError("poll_interval_seconds must be positive")
        self.timeout_seconds = timeout_seconds
        self.poll_interval_seconds = float(poll_interval_seconds)
        self.client_id = client_id or str(uuid.uuid4())
        # AnimeProductionJob normalizes the scene plan; configure the pose clip here.
        self.pose_video = Path(pose_video).expanduser().resolve() if pose_video else None
        self.positive_input = positive_input
        self.negative_input = negative_input
        self.pose_input = pose_input
        self.output_fps_input = output_fps_input

    def _json_request(self, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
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
            raise ComfyUIProviderError(f"ComfyUI API request failed at {path}: {exc}") from exc
        if not isinstance(result, dict):
            raise ComfyUIProviderError(f"ComfyUI returned an invalid response at {path}")
        return result

    def _prepare_pose_video(self, pose_video: str | Path) -> str:
        source = Path(pose_video).expanduser().resolve()
        if not source.is_file():
            raise ComfyUIProviderError(f"pose video not found: {source}")
        if source.suffix.lower() not in {".mp4", ".mov", ".mkv", ".webm", ".avi"}:
            raise ComfyUIProviderError("pose video must be a supported video file")
        self.input_dir.mkdir(parents=True, exist_ok=True)
        target_name = f"untraced_pose_{uuid.uuid4().hex}{source.suffix.lower()}"
        target = self.input_dir / target_name
        shutil.copy2(source, target)
        return target_name

    def _wait_for_history(self, prompt_id: str) -> dict[str, Any]:
        deadline = time.monotonic() + self.timeout_seconds
        while time.monotonic() < deadline:
            history = self._json_request(f"/history/{urllib.parse.quote(prompt_id)}")
            entry = history.get(prompt_id)
            if isinstance(entry, dict):
                status = entry.get("status", {})
                status_text = str(status.get("status_str", "")).lower() if isinstance(status, dict) else ""
                if status_text in {"error", "failed"}:
                    messages = status.get("messages", []) if isinstance(status, dict) else []
                    raise ComfyUIProviderError(f"ComfyUI workflow failed: {messages}")
                if isinstance(entry.get("outputs"), dict) and entry["outputs"]:
                    return entry
            time.sleep(self.poll_interval_seconds)
        raise ComfyUIProviderError(
            f"ComfyUI job {prompt_id} did not finish within {self.timeout_seconds} seconds"
        )

    def _download(self, info: dict[str, str], destination: Path) -> None:
        query = urllib.parse.urlencode(info)
        request = urllib.request.Request(f"{self.server_url}/view?{query}")
        try:
            with urllib.request.urlopen(request, timeout=180) as response:
                data = response.read()
        except urllib.error.URLError as exc:
            raise ComfyUIProviderError(f"could not download ComfyUI output: {exc}") from exc
        if not data:
            raise ComfyUIProviderError("ComfyUI returned an empty output file")
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data)

    @staticmethod
    def _scene_prompt(plan: dict[str, Any]) -> str:
        descriptions = []
        for scene in plan.get("scenes", []):
            if not isinstance(scene, dict):
                continue
            descriptions.extend(
                str(scene.get(key, "")).strip()
                for key in ("visual_description", "action", "emotion", "camera")
                if str(scene.get(key, "")).strip()
            )
        character_notes = []
        for character_id, character in (plan.get("characters") or {}).items():
            if isinstance(character, dict):
                description = str(character.get("description", "")).strip()
                if description:
                    character_notes.append(f"{character_id}: {description}")
        pieces = [
            "consistent 2D anime animation, stable character identity, clean lineart",
            str(plan.get("title", "")).strip(),
            *character_notes,
            *descriptions,
        ]
        return ", ".join(item for item in pieces if item)

    def generate_from_scene_plan(
        self,
        plan: dict[str, Any],
        *,
        assets_dir: str,
        scene_backgrounds: dict[str, str],
        character_rigs: dict[str, dict[str, Any]],
        output_file: str,
        fps: int = 60,
    ) -> dict[str, Any]:
        del assets_dir, scene_backgrounds, character_rigs  # ComfyUI consumes pose video + workflow assets.
        if not isinstance(plan, dict):
            raise ComfyUIProviderError("scene plan must be an object")
        pose_video = plan.get("pose_video") or self.pose_video
        if not pose_video:
            raise ComfyUIProviderError(
                "scene plan requires pose_video pointing to a reference motion video"
            )
        if isinstance(fps, bool) or not isinstance(fps, int) or not 1 <= fps <= 60:
            raise ComfyUIProviderError("fps must be an integer between 1 and 60")
        try:
            workflow = json.loads(self.workflow_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ComfyUIProviderError(f"could not read ComfyUI API workflow: {exc}") from exc
        if not isinstance(workflow, dict) or not workflow:
            raise ComfyUIProviderError("ComfyUI API workflow must be a non-empty object")

        pose_name = self._prepare_pose_video(pose_video)
        positive = str(plan.get("positive_prompt") or self._scene_prompt(plan))
        negative = str(plan.get("negative_prompt") or
                       "flicker, inconsistent face, extra limbs, deformed hands, blurry, 3d render")
        _set_node_input(workflow, self.node_ids["positive_prompt"], self.positive_input, positive)
        _set_node_input(workflow, self.node_ids["negative_prompt"], self.negative_input, negative)
        _set_node_input(workflow, self.node_ids["pose_video"], self.pose_input, pose_name)
        output_node = workflow.get(self.output_node_id)
        if not isinstance(output_node, dict) or not isinstance(output_node.get("inputs"), dict):
            raise ComfyUIProviderError(f"output node {self.output_node_id!r} is missing")
        if self.output_fps_input in output_node["inputs"]:
            output_node["inputs"][self.output_fps_input] = fps

        queued = self._json_request("/prompt", {"prompt": workflow, "client_id": self.client_id})
        prompt_id = queued.get("prompt_id")
        if not prompt_id:
            raise ComfyUIProviderError(f"ComfyUI did not return prompt_id: {queued}")
        history = self._wait_for_history(str(prompt_id))
        media_info = _extract_output_file(history, self.output_node_id)
        target = Path(output_file).expanduser().resolve()
        raw = target.with_name(f".{target.stem}.comfyui-raw.mp4")
        try:
            self._download(media_info, raw)
            ffmpeg = shutil.which("ffmpeg")
            if ffmpeg is None:
                raise ComfyUIProviderError("ffmpeg is required for final H.264 encoding")
            target.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(
                [
                    ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                    "-i", str(raw), "-vf", f"fps={fps},format=yuv420p",
                    "-c:v", "libx264", "-crf", "18", "-preset", "slow",
                    "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
                    str(target),
                ],
                check=True, capture_output=True, text=True,
            )
        except subprocess.CalledProcessError as exc:
            detail = (exc.stderr or exc.stdout or str(exc)).strip()
            raise ComfyUIProviderError(f"FFmpeg final encode failed: {detail}") from exc
        finally:
            raw.unlink(missing_ok=True)
        if not target.is_file() or target.stat().st_size <= 0:
            raise ComfyUIProviderError("ComfyUI/FFmpeg completed without a final MP4")
        return {
            "provider": "comfyui_api",
            "status": "completed",
            "prompt_id": str(prompt_id),
            "fps": fps,
            "output_node_id": self.output_node_id,
            "source_media": media_info,
            "pose_video_input": pose_name,
        }
