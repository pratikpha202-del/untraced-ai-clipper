"""Google Cloud Veo 3.1 reference-to-video adapter.

Uses Vertex AI Application Default Credentials (not a Gemini API key).
Reference images must be 1–3 views of ONE subject, as required by Veo.
The caller owns uploading/retaining source images and the output GCS bucket.
"""
from __future__ import annotations

import base64
import mimetypes
import os
import time
from pathlib import Path
from typing import Any, Callable

import requests


class VideoProviderError(RuntimeError):
    """Raised when video generation cannot be submitted or completed."""


class VeoReferenceVideoProvider:
    """Submit and poll a Veo 3.1 reference-to-video job on Vertex AI."""

    def __init__(
        self,
        project_id: str | None = None,
        output_uri: str | None = None,
        *,
        location: str = "us-central1",
        model: str = "veo-3.1-fast-generate-001",
        resolution: str = "720p",
        credentials: Any = None,
        session: Any = None,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
        poll_interval: float = 15,
        timeout_seconds: float = 900,
        allow_paid_generation: bool = False,
    ) -> None:
        self.project_id = (project_id or os.getenv("GOOGLE_CLOUD_PROJECT") or "").strip()
        self.output_uri = (output_uri or os.getenv("UNTRACED_VIDEO_OUTPUT_GCS_URI") or "").strip()
        self.location = location.strip()
        self.model = model.strip()
        self.resolution = resolution
        self.credentials = credentials
        self.session = session or requests.Session()
        self.sleep = sleep
        self.monotonic = monotonic
        self.poll_interval = max(1.0, float(poll_interval))
        self.timeout_seconds = max(1.0, float(timeout_seconds))
        # Paid cloud generation is blocked unless a caller explicitly opts in.
        self.allow_paid_generation = bool(allow_paid_generation)
        if not self.project_id:
            raise VideoProviderError("Set GOOGLE_CLOUD_PROJECT for Vertex AI video generation.")
        if not self.output_uri.startswith("gs://"):
            raise VideoProviderError("Set UNTRACED_VIDEO_OUTPUT_GCS_URI to a private gs:// bucket/prefix.")
        if not self.location or "/" in self.location:
            raise VideoProviderError("Invalid Vertex AI location.")
        if self.model not in {"veo-3.1-generate-001", "veo-3.1-fast-generate-001"}:
            raise VideoProviderError("Unsupported Veo model. Use a GA veo-3.1 model ID.")
        if self.resolution not in {"720p", "1080p"}:
            raise VideoProviderError("Veo 3.1 resolution must be 720p or 1080p.")

    def _get_session(self):
        if self.credentials is None:
            try:
                import google.auth
                from google.auth.transport.requests import Request
                self.credentials, _ = google.auth.default(
                    scopes=["https://www.googleapis.com/auth/cloud-platform"]
                )
            except Exception as exc:
                raise VideoProviderError(
                    "Vertex AI authentication unavailable. Configure Google Cloud "
                    "Application Default Credentials or a workload identity."
                ) from exc
        if not getattr(self.credentials, "valid", False):
            try:
                from google.auth.transport.requests import Request
                self.credentials.refresh(Request())
            except Exception as exc:
                raise VideoProviderError("Could not refresh Google Cloud credentials.") from exc
        token = getattr(self.credentials, "token", None)
        if not token:
            raise VideoProviderError("Google Cloud credentials returned no access token.")
        self.session.headers.update({
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        })
        return self.session

    @staticmethod
    def _encode_reference(path: str | Path) -> dict[str, Any]:
        file_path = Path(path)
        if not file_path.is_file():
            raise VideoProviderError(f"Reference image does not exist: {file_path}")
        mime_type, _ = mimetypes.guess_type(file_path.name)
        if mime_type not in {"image/jpeg", "image/png"}:
            raise VideoProviderError("Veo subject references must be JPEG or PNG images.")
        return {
            "image": {
                "bytesBase64Encoded": base64.b64encode(file_path.read_bytes()).decode("ascii"),
                "mimeType": mime_type,
            },
            "referenceType": "asset",
        }

    def submit(
        self,
        prompt: str,
        reference_images: list[str | Path],
        *,
        aspect_ratio: str = "9:16",
        seed: int | None = None,
        negative_prompt: str | None = None,
    ) -> dict[str, str]:
        """Submit one 8-second shot; reference images must show one subject."""
        if not self.allow_paid_generation:
            raise VideoProviderError(
                "Paid video generation is disabled by UNTRACED's zero-paid policy. "
                "Use the free/local provider router instead."
            )
        prompt = str(prompt or "").strip()
        if not prompt:
            raise VideoProviderError("A non-empty scene prompt is required.")
        if aspect_ratio not in {"9:16", "16:9"}:
            raise VideoProviderError("aspect_ratio must be 9:16 or 16:9.")
        if not 1 <= len(reference_images) <= 3:
            raise VideoProviderError("Provide 1–3 reference images for one subject.")
        if seed is not None and not 0 <= int(seed) <= 4294967295:
            raise VideoProviderError("seed must be an unsigned 32-bit integer.")

        instance: dict[str, Any] = {
            "prompt": prompt,
            "referenceImages": [self._encode_reference(path) for path in reference_images],
        }
        parameters: dict[str, Any] = {
            "aspectRatio": aspect_ratio,
            "durationSeconds": 8,
            "storageUri": self.output_uri.rstrip("/") + "/",
            "sampleCount": 1,
            "resolution": self.resolution,
            "personGeneration": "allow_adult",
        }
        if seed is not None:
            parameters["seed"] = int(seed)
        if negative_prompt:
            parameters["negativePrompt"] = str(negative_prompt).strip()

        url = (
            f"https://{self.location}-aiplatform.googleapis.com/v1/projects/"
            f"{self.project_id}/locations/{self.location}/publishers/google/models/"
            f"{self.model}:predictLongRunning"
        )
        response = self._get_session().post(
            url, json={"instances": [instance], "parameters": parameters}, timeout=60
        )
        response.raise_for_status()
        payload = response.json()
        operation_name = payload.get("name")
        if not operation_name:
            raise VideoProviderError("Veo did not return a long-running operation name.")
        return {"operation_name": operation_name, "model": self.model, "status": "submitted"}

    def poll(self, operation_name: str) -> dict[str, Any]:
        """Fetch one operation status without blocking."""
        if not operation_name or not operation_name.startswith(
            f"projects/{self.project_id}/locations/{self.location}/"
        ):
            raise VideoProviderError("Operation name does not belong to this project/location.")
        url = (
            f"https://{self.location}-aiplatform.googleapis.com/v1/projects/"
            f"{self.project_id}/locations/{self.location}/publishers/google/models/"
            f"{self.model}:fetchPredictOperation"
        )
        response = self._get_session().post(
            url, json={"operationName": operation_name}, timeout=30
        )
        response.raise_for_status()
        payload = response.json()
        if payload.get("error"):
            raise VideoProviderError(f"Veo generation failed: {payload['error']}")
        return payload

    def wait(self, operation_name: str) -> dict[str, Any]:
        """Poll until completion or timeout; return operation payload and GCS video URI."""
        deadline = self.monotonic() + self.timeout_seconds
        while self.monotonic() < deadline:
            result = self.poll(operation_name)
            if result.get("done"):
                videos = (result.get("response") or {}).get("videos") or []
                if not videos:
                    raise VideoProviderError(
                        "Veo operation completed without a video. It may have been safety-filtered."
                    )
                video_uri = videos[0].get("gcsUri")
                if not video_uri or not video_uri.startswith("gs://"):
                    raise VideoProviderError("Veo response did not contain a GCS MP4 URI.")
                return {"operation": result, "video_uri": video_uri, "status": "completed"}
            self.sleep(min(self.poll_interval, max(0.0, deadline - self.monotonic())))
        raise TimeoutError(
            f"Veo operation did not finish within {int(self.timeout_seconds)} seconds: "
            f"{operation_name}"
        )
