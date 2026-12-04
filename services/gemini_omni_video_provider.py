"""Gemini Omni 1.2 Flash reference-to-video adapter on Vertex AI.

Uses the global Interactions API with Google Cloud ADC/workload identity.
Reference assets must already be accessible from Cloud Storage (gs:// URIs).
The adapter supports image and video references; it does not upload assets.
"""
from __future__ import annotations

import os
import re
import time
from typing import Any, Callable
from urllib.parse import quote

import requests


class GeminiOmniVideoError(RuntimeError):
    """Raised when a Gemini Omni video job cannot be submitted or completed."""


_IMAGE_MIMES = {
    "image/png", "image/jpeg", "image/webp", "image/heic", "image/heif",
}
_VIDEO_MIMES = {
    "video/3gpp", "video/mp4", "video/mpeg", "video/quicktime",
    "video/webm", "video/x-flv", "video/x-ms-wmv",
}
_ALLOWED_RESOLUTIONS = {"360p", "720p", "1080p", "4k"}


class GeminiOmniReferenceVideoProvider:
    """Generate a video from a prompt and one or more GCS reference assets."""

    def __init__(
        self,
        project_id: str | None = None,
        output_uri: str | None = None,
        *,
        model: str = "gemini-omni-1.2-flash",
        credentials: Any = None,
        session: Any = None,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
        poll_interval: float = 10,
        timeout_seconds: float = 900,
        allow_paid_generation: bool = False,
    ) -> None:
        self.project_id = (project_id or os.getenv("GOOGLE_CLOUD_PROJECT") or "").strip()
        self.output_uri = (output_uri or os.getenv("UNTRACED_VIDEO_OUTPUT_GCS_URI") or "").strip()
        self.model = model.strip()
        self.credentials = credentials
        self.session = session or requests.Session()
        self.sleep = sleep
        self.monotonic = monotonic
        self.poll_interval = max(1.0, float(poll_interval))
        self.timeout_seconds = max(1.0, float(timeout_seconds))
        # Paid cloud generation is blocked unless a caller explicitly opts in.
        self.allow_paid_generation = bool(allow_paid_generation)
        if not self.project_id:
            raise GeminiOmniVideoError("Set GOOGLE_CLOUD_PROJECT for Gemini Omni on Vertex AI.")
        if not self.output_uri.startswith("gs://"):
            raise GeminiOmniVideoError(
                "Set UNTRACED_VIDEO_OUTPUT_GCS_URI to a private gs:// bucket/prefix."
            )
        if self.model != "gemini-omni-1.2-flash":
            raise GeminiOmniVideoError("Only the documented GA gemini-omni-1.2-flash model is enabled.")

    def _get_session(self):
        if self.credentials is None:
            try:
                import google.auth
                self.credentials, _ = google.auth.default(
                    scopes=["https://www.googleapis.com/auth/cloud-platform"]
                )
            except Exception as exc:
                raise GeminiOmniVideoError(
                    "Vertex AI authentication unavailable. Configure Google Cloud "
                    "Application Default Credentials or a workload identity."
                ) from exc
        if not getattr(self.credentials, "valid", False):
            try:
                from google.auth.transport.requests import Request
                self.credentials.refresh(Request())
            except Exception as exc:
                raise GeminiOmniVideoError("Could not refresh Google Cloud credentials.") from exc
        token = getattr(self.credentials, "token", None)
        if not token:
            raise GeminiOmniVideoError("Google Cloud credentials returned no access token.")
        self.session.headers.update({
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        })
        return self.session

    @staticmethod
    def _normalize_reference(asset: dict[str, Any]) -> dict[str, str]:
        if not isinstance(asset, dict):
            raise GeminiOmniVideoError("Each reference asset must be an object.")
        kind = str(asset.get("type", "")).strip().lower()
        uri = str(asset.get("uri", "")).strip()
        mime_type = str(asset.get("mime_type", "")).strip().lower()
        if kind not in {"image", "video"}:
            raise GeminiOmniVideoError("Reference asset type must be image or video.")
        if not uri.startswith("gs://") or len(uri) <= 5:
            raise GeminiOmniVideoError("Reference assets must use accessible gs:// URIs.")
        allowed = _IMAGE_MIMES if kind == "image" else _VIDEO_MIMES
        if mime_type not in allowed:
            raise GeminiOmniVideoError(f"Unsupported {kind} reference MIME type: {mime_type}")
        return {"type": kind, "uri": uri, "mime_type": mime_type}

    def submit(
        self,
        prompt: str,
        reference_assets: list[dict[str, Any]],
        *,
        aspect_ratio: str = "9:16",
        duration_seconds: int = 8,
        resolution: str = "720p",
    ) -> dict[str, str]:
        """Submit an asynchronous reference-to-video generation request."""
        if not self.allow_paid_generation:
            raise GeminiOmniVideoError(
                "Paid video generation is disabled by UNTRACED's zero-paid policy. "
                "Use the free/local provider router instead."
            )
        prompt = str(prompt or "").strip()
        if not prompt:
            raise GeminiOmniVideoError("A non-empty scene prompt is required.")
        if aspect_ratio not in {"9:16", "16:9"}:
            raise GeminiOmniVideoError("aspect_ratio must be 9:16 or 16:9.")
        try:
            duration_seconds = int(duration_seconds)
        except (TypeError, ValueError) as exc:
            raise GeminiOmniVideoError("duration_seconds must be an integer from 3 to 15.") from exc
        if not 3 <= duration_seconds <= 15:
            raise GeminiOmniVideoError("Gemini Omni duration must be between 3 and 15 seconds.")
        if resolution not in _ALLOWED_RESOLUTIONS:
            raise GeminiOmniVideoError("resolution must be 360p, 720p, 1080p or 4k.")
        if not isinstance(reference_assets, list) or not reference_assets:
            raise GeminiOmniVideoError("Provide at least one image or video reference asset.")
        references = [self._normalize_reference(item) for item in reference_assets]

        inputs: list[dict[str, str]] = [{
            "type": "text",
            "text": (
                prompt + " Use the supplied image and video assets as visual references. "
                "Follow the scene action and preserve relevant character and art-style continuity."
            ),
        }]
        inputs.extend({
            "type": item["type"],
            "uri": item["uri"],
            "mime_type": item["mime_type"],
        } for item in references)

        body = {
            "model": self.model,
            "background": True,
            "input": inputs,
            "response_format": [{
                "type": "video",
                "delivery": "uri",
                "gcs_uri": self.output_uri.rstrip("/") + "/",
                "aspect_ratio": aspect_ratio,
                "resolution": resolution,
                "duration": f"{duration_seconds}s",
            }],
            "generation_config": {
                "video_config": {"task": "reference_to_video"},
            },
        }
        url = (
            "https://aiplatform.googleapis.com/v1beta1/projects/"
            f"{self.project_id}/locations/global/interactions"
        )
        response = self._get_session().post(url, json=body, timeout=60)
        response.raise_for_status()
        payload = response.json()
        interaction_id = payload.get("id")
        if not interaction_id:
            raise GeminiOmniVideoError("Gemini Omni did not return an interaction ID.")
        return {
            "interaction_id": str(interaction_id),
            "model": self.model,
            "status": str(payload.get("status", "in_progress")),
        }

    def poll(self, interaction_id: str) -> dict[str, Any]:
        """Fetch one asynchronous interaction status without blocking."""
        interaction_id = str(interaction_id or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]+", interaction_id):
            raise GeminiOmniVideoError("Invalid Gemini Omni interaction ID.")
        url = (
            "https://aiplatform.googleapis.com/v1beta1/projects/"
            f"{self.project_id}/locations/global/interactions/{quote(interaction_id, safe='')}"
        )
        response = self._get_session().get(url, timeout=30)
        response.raise_for_status()
        payload = response.json()
        if payload.get("error") or payload.get("status") in {"failed", "cancelled"}:
            raise GeminiOmniVideoError(f"Gemini Omni generation failed: {payload.get('error') or payload.get('status')}")
        return payload

    def wait(self, interaction_id: str) -> dict[str, Any]:
        """Poll to completion and return the private GCS video URI."""
        deadline = self.monotonic() + self.timeout_seconds
        while self.monotonic() < deadline:
            result = self.poll(interaction_id)
            status = result.get("status")
            if status == "completed":
                for step in result.get("steps", []):
                    if step.get("type") != "model_output":
                        continue
                    for item in step.get("content", []):
                        uri = item.get("uri")
                        if item.get("type") == "video" and isinstance(uri, str) and uri.startswith("gs://"):
                            return {"interaction": result, "video_uri": uri, "status": "completed"}
                raise GeminiOmniVideoError(
                    "Gemini Omni completed without a GCS video URI; inspect interaction output."
                )
            if status in {"failed", "cancelled"}:
                raise GeminiOmniVideoError(f"Gemini Omni generation ended with status: {status}")
            self.sleep(min(self.poll_interval, max(0.0, deadline - self.monotonic())))
        raise TimeoutError(
            f"Gemini Omni interaction did not finish within {int(self.timeout_seconds)} seconds: "
            f"{interaction_id}"
        )
