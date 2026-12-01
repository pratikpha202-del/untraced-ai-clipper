"""S3-compatible durable artifact storage (Cloudflare R2 supported)."""
from __future__ import annotations

import os


def _setting(name: str) -> str | None:
    value = os.getenv(name)
    if value:
        return value
    try:
        import streamlit as st
        value = st.secrets.get(name)
        return str(value) if value else None
    except Exception:
        return None


def storage_configured() -> bool:
    return all(_setting(key) for key in (
        "R2_ENDPOINT_URL", "R2_BUCKET", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY"
    ))


def _client():
    if not storage_configured():
        raise RuntimeError(
            "Configure R2_ENDPOINT_URL, R2_BUCKET, R2_ACCESS_KEY_ID and "
            "R2_SECRET_ACCESS_KEY in the worker/app environment."
        )
    try:
        import boto3
    except ImportError as exc:
        raise RuntimeError("Install boto3 to use durable artifact storage.") from exc
    return boto3.client(
        "s3",
        endpoint_url=_setting("R2_ENDPOINT_URL"),
        aws_access_key_id=_setting("R2_ACCESS_KEY_ID"),
        aws_secret_access_key=_setting("R2_SECRET_ACCESS_KEY"),
        region_name="auto",
    )


def upload_file(local_path: str, object_key: str) -> str:
    bucket = _setting("R2_BUCKET")
    _client().upload_file(local_path, bucket, object_key)
    return object_key


def download_file(object_key: str, local_path: str) -> str:
    import os
    os.makedirs(os.path.dirname(local_path) or ".", exist_ok=True)
    _client().download_file(_setting("R2_BUCKET"), object_key, local_path)
    return local_path
