"""Authenticated bridge from the 2D engine to UNTRACED's private Workers AI route.

The runner token is read only from the environment. Image bytes are never sent to
Telegram; callers receive them in memory for local QC and private Drive storage.
"""
from __future__ import annotations

import base64
import io
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from PIL import Image


class WorkersAIGenerationError(RuntimeError):
    """A safe, explicit error from the private Workers AI image route."""


class FreeWorkersAIQuotaExceeded(WorkersAIGenerationError):
    """Workers AI's free daily Neuron allocation is exhausted; callers must pause."""

    def __init__(self, message: str, quota: dict[str, Any] | None = None, *, provider: str = "Cloudflare Workers AI") -> None:
        super().__init__(message)
        self.quota = quota if isinstance(quota, dict) else {
            "limit_neurons_per_day": 10000,
            "reset_policy": "Cloudflare provider daily reset",
        }
        self.provider = provider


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
        session: Any | None = None,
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

        headers = {
            "Authorization": "Bearer " + self.token,
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "UNTRACED-2D-Engine/1.0",
        }
        body: dict[str, Any] = {}
        status_code = 0
        # Workers AI may transiently return 502/503 during capacity spikes.
        # Retry only explicitly retryable service failures; never retry quota exhaustion.
        for attempt in range(3):
            try:
                if self.session is not None:
                    response = self.session.post(
                        self.worker_url + "/internal/generate-character-asset",
                        headers=headers,
                        json=payload,
                        timeout=self.timeout,
                    )
                    status_code = int(response.status_code)
                    body = response.json()
                else:
                    request = urllib.request.Request(
                        self.worker_url + "/internal/generate-character-asset",
                        data=json.dumps(payload).encode("utf-8"),
                        headers=headers,
                        method="POST",
                    )
                    try:
                        with urllib.request.urlopen(request, timeout=max(self.timeout)) as raw:
                            status_code = int(raw.status)
                            raw_body = raw.read()
                    except urllib.error.HTTPError as exc:
                        status_code = int(exc.code)
                        raw_body = exc.read()
                    body = json.loads(raw_body.decode("utf-8"))
            except Exception as exc:
                if attempt >= 2:
                    raise WorkersAIGenerationError(f"Private Workers AI request failed: {exc}") from exc
                time.sleep(1.5 * (attempt + 1))
                continue

            if not isinstance(body, dict):
                raise WorkersAIGenerationError("Private Workers AI returned an invalid JSON object.")
            if status_code == 429 and body.get("error") == "workers_ai_daily_neuron_limit":
                raise FreeWorkersAIQuotaExceeded(
                    "Cloudflare Workers AI daily free Neuron allocation exhausted. "
                    "Pause character generation and retry after the provider reset; no paid fallback.",
                    quota=body.get("quota")
                )
            if 200 <= status_code < 300 and isinstance(body.get("image"), str):
                break
            retryable = body.get("retryable") is True or status_code in (502, 503, 504)
            if not retryable or attempt >= 2:
                detail = str(body.get("provider_error") or body.get("error") or status_code)
                raise WorkersAIGenerationError("Private Workers AI generation failed: " + detail)
            time.sleep(2.0 * (attempt + 1))
        if not isinstance(body, dict):
            raise WorkersAIGenerationError("Private Workers AI returned an invalid JSON object.")
        if status_code == 429 and body.get("error") == "workers_ai_daily_neuron_limit":
            raise FreeWorkersAIQuotaExceeded(
                "Cloudflare Workers AI daily free Neuron allocation exhausted. "
                "Pause character generation and retry after the provider reset; no paid fallback.",
                quota=body.get("quota")
            )
        if not 200 <= status_code < 300 or not isinstance(body.get("image"), str):
            raise WorkersAIGenerationError(
                "Private Workers AI generation failed: " + str(body.get("error") or status_code)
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
