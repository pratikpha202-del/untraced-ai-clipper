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


def upload_social_media(local_path: str, *, expires_in: int = 3600) -> tuple[str, str]:
    """Upload one MP4 to private R2 and return a short-lived signed HTTPS URL.

    Meta fetches the URL during Reel processing. The caller must delete the
    returned object key after publishing has completed or failed.
    """
    import os
    import uuid
    from pathlib import Path

    path = Path(local_path)
    if not path.is_file() or path.stat().st_size <= 0:
        raise ValueError("The video file is missing or empty.")
    if path.suffix.lower() not in {".mp4", ".mov"}:
        raise ValueError("Social publishing supports MP4 or MOV files.")
    if not 300 <= int(expires_in) <= 7200:
        raise ValueError("Signed media URL expiry must be between 5 minutes and 2 hours.")
    bucket = _setting("R2_BUCKET")
    key = f"temporary/social-publish/{uuid.uuid4().hex}{path.suffix.lower()}"
    client = _client()
    client.upload_file(
        str(path), bucket, key,
        ExtraArgs={"ContentType": "video/mp4" if path.suffix.lower() == ".mp4" else "video/quicktime"},
    )
    try:
        url = client.generate_presigned_url(
            "get_object",
            Params={"Bucket": bucket, "Key": key},
            ExpiresIn=int(expires_in),
            HttpMethod="GET",
        )
    except Exception:
        client.delete_object(Bucket=bucket, Key=key)
        raise
    if not isinstance(url, str) or not url.startswith("https://"):
        client.delete_object(Bucket=bucket, Key=key)
        raise RuntimeError("R2 did not return a secure HTTPS media URL.")
    return url, key
