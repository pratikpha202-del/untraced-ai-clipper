"""Authenticated bridge from the 2D engine to UNTRACED's private Workers AI route.

The runner token is read only from the environment. Image bytes are never sent to
Telegram; callers receive them in memory for local QC and private Drive storage.
"""
from __future__ import annotations

import base64
import io
import os
from pathlib import Path
from typing import Any

import requests
from PIL import Image


class WorkersAIGenerationError(RuntimeError):
    """A safe, explicit error from the private Workers AI image route."""


class FreeWorkersAIQuotaExceeded(WorkersAIGenerationError):
    """Workers AI's free daily Neuron allocation is exhausted; callers must pause."""

    def __init__(self, message: str, quota: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.quota = quota if isinstance(quota, dict) else {
            "limit_neurons_per_day": 10000,
            "reset_policy": "Cloudflare provider daily reset",
        }


class CloudflareWorkersAIImageGenerator:
    """Callable image_generator compatible with generate_character_asset_pack."""

    def __init__(
        self,
        *,
        worker_url: str | None = None,
        token: str | None = None,
        project_id: str,
        user_id: str,
        timeout: tuple[int, int] = (20, 180),
        session: Any = requests,
    ) -> None:
        self.worker_url = (worker_url or os.environ.get("UNTRACED_WORKER_URL", "")).rstrip("/")
        self.token = token or os.environ.get("RENDER_RUNNER_TOKEN", "")
        self.project_id = str(project_id).strip()
        self.user_id = str(user_id).strip()
        self.timeout = timeout
        self.session = session
        if not self.worker_url or not self.token:
            raise WorkersAIGenerationError("Private Workers AI URL/token is not configured.")
        if not self.project_id or not self.user_id:
            raise WorkersAIGenerationError("Project and owner IDs are required for private image generation.")

    @staticmethod
    def _reference_png(path: str | Path) -> bytes:
        source_path = Path(path)
        if not source_path.is_file():
            raise WorkersAIGenerationError("Canonical character reference image is missing.")
        try:
            with Image.open(source_path) as source:
                image = source.convert("RGBA")
                data = b""
                for edge in (448, 384, 320, 256):
                    candidate = image.copy()
                    candidate.thumbnail((edge, edge), Image.Resampling.LANCZOS)
                    buffer = io.BytesIO()
                    candidate.save(buffer, format="PNG", optimize=True)
                    data = buffer.getvalue()
                    if len(data) <= 1_400_000:
                        break
        except Exception as exc:
            raise WorkersAIGenerationError(f"Canonical reference PNG could not be prepared: {exc}") from exc
        if not data:
            raise WorkersAIGenerationError("Canonical reference PNG is empty.")
        return data

    def __call__(self, *, prompt: str, reference_image: str | Path | None) -> bytes:
        text = str(prompt or "").strip()
        if not text or len(text) > 2048:
            raise WorkersAIGenerationError("Image prompt must contain 1–2048 characters.")
        payload: dict[str, Any] = {
            "project_id": self.project_id,
            "user_id": self.user_id,
            "prompt": text,
        }
        if reference_image is not None:
            reference_bytes = self._reference_png(reference_image)
            payload["reference_image_base64"] = base64.b64encode(reference_bytes).decode("ascii")
            payload["reference_mime_type"] = "image/png"

        try:
            response = self.session.post(
                self.worker_url + "/internal/generate-character-asset",
                headers={
                    "Authorization": "Bearer " + self.token,
                    "Content-Type": "application/json",
                    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
                    "Accept": "application/json",
                    "Accept-Language": "en-US,en;q=0.9",
                    "sec-ch-ua": '"Chromium";v="131", "Google Chrome";v="131", "Not_A Brand";v="24"',
                    "sec-ch-ua-mobile": "?0",
                    "sec-ch-ua-platform": '"Linux"',
                    "Sec-Fetch-Site": "none",
                    "Sec-Fetch-Mode": "cors",
                    "Sec-Fetch-Dest": "empty",
                },
                json=payload,
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise WorkersAIGenerationError(f"Private Workers AI request failed: {exc}") from exc

        try:
            body = response.json()
        except Exception as exc:
            raise WorkersAIGenerationError("Private Workers AI returned a non-JSON response.") from exc
        if response.status_code == 429 and body.get("error") == "workers_ai_daily_neuron_limit":
            raise FreeWorkersAIQuotaExceeded(
                "Cloudflare Workers AI daily free Neuron allocation exhausted. "
                "Pause character generation and retry after the provider reset; no paid fallback.",
                quota=body.get("quota")
            )
        if not response.ok or not isinstance(body.get("image"), str):
            raise WorkersAIGenerationError(
                "Private Workers AI generation failed: " + str(body.get("error") or response.status_code)
            )
        try:
            image_bytes = base64.b64decode(body["image"], validate=True)
            with Image.open(io.BytesIO(image_bytes)) as image:
                image.load()
                output = io.BytesIO()
                image.convert("RGBA").save(output, format="PNG", optimize=True)
                return output.getvalue()
        except Exception as exc:
            raise WorkersAIGenerationError(f"Workers AI returned an invalid image payload: {exc}") from exc
