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


def upload_file(local_path: str, object_key: str, content_type: str | None = None) -> str:
    bucket = _setting("R2_BUCKET")
    extra_args = {"ContentType": content_type} if content_type else None
    if extra_args:
        _client().upload_file(local_path, bucket, object_key, ExtraArgs=extra_args)
    else:
        _client().upload_file(local_path, bucket, object_key)
    return object_key


def download_file(object_key: str, local_path: str) -> str:
    import os
    os.makedirs(os.path.dirname(local_path) or ".", exist_ok=True)
    _client().download_file(_setting("R2_BUCKET"), object_key, local_path)
    return local_path


def put_json(object_key: str, payload: dict) -> str:
    """Persist a small JSON document in the configured private R2 bucket."""
    import json
    import re
    if not re.fullmatch(r"[A-Za-z0-9_./-]{1,512}", object_key) or ".." in object_key.split("/"):
        raise ValueError("Invalid storage object key.")
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    _client().put_object(
        Bucket=_setting("R2_BUCKET"),
        Key=object_key,
        Body=body,
        ContentType="application/json",
    )
    return object_key


def get_json(object_key: str) -> dict | None:
    """Read a private JSON document from R2; return None only when it is absent."""
    import json
    import re
    if not re.fullmatch(r"[A-Za-z0-9_./-]{1,512}", object_key) or ".." in object_key.split("/"):
        raise ValueError("Invalid storage object key.")
    try:
        response = _client().get_object(Bucket=_setting("R2_BUCKET"), Key=object_key)
    except Exception as exc:
        code = getattr(exc, "response", {}).get("Error", {}).get("Code")
        if code in {"NoSuchKey", "404", "NotFound"}:
            return None
        raise
    raw = response["Body"].read()
    value = json.loads(raw.decode("utf-8"))
    if not isinstance(value, dict):
        raise ValueError("Stored JSON document must be an object.")
    return value


def delete_object(object_key: str) -> None:
    """Delete one private object from the configured R2 bucket."""
    import re
    if not re.fullmatch(r"[A-Za-z0-9_./-]{1,512}", object_key) or ".." in object_key.split("/"):
        raise ValueError("Invalid storage object key.")
    _client().delete_object(Bucket=_setting("R2_BUCKET"), Key=object_key)


def create_presigned_download_url(object_key: str, expires_in: int = 3600) -> str:
    """Create a short-lived HTTPS GET URL so Meta can fetch a private R2 video."""
    import re
    if not re.fullmatch(r"[A-Za-z0-9_./-]{1,512}", object_key) or ".." in object_key.split("/"):
        raise ValueError("Invalid storage object key.")
    if not isinstance(expires_in, int) or not 60 <= expires_in <= 86400:
        raise ValueError("Presigned URL expiry must be between 60 and 86400 seconds.")
    return _client().generate_presigned_url(
        "get_object",
        Params={"Bucket": _setting("R2_BUCKET"), "Key": object_key, "ResponseContentType": "video/mp4"},
        ExpiresIn=expires_in,
    )