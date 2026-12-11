"""Import a small, license-filtered Openverse image set into private Drive quarantine.

Openverse is a discovery index, not a guarantee of rights. This importer accepts
only CC0 results, stores per-image provenance, and keeps every item quarantined
until a human checks the original landing page and visual suitability.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from PIL import Image, UnidentifiedImageError

from services.google_drive import ensure_folder, upload_file

API_URL = "https://api.openverse.org/v1/images/"
MAX_RESULTS = 5
STARTER_QUERIES = [
    "Indian temple architecture",
    "ancient library interior",
    "forest path landscape",
    "Indian village street",
    "school classroom interior",
]
MAX_IMAGE_BYTES = 15 * 1024 * 1024
MIME_EXTENSIONS = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
}


def _https_url(value: str, field: str) -> str:
    parsed = urlparse(str(value or ""))
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError(f"{field} must be a public HTTPS URL.")
    return str(value)


def _slug(value: str) -> str:
    result = re.sub(r"[^a-z0-9]+", "-", str(value or "").lower()).strip("-")
    return (result or "openverse-assets")[:64]


def import_openverse_to_drive(query: str, session: dict,
                              drive_config: dict[str, str],
                              max_items: int = MAX_RESULTS) -> dict:
    """Search Openverse for CC0 commercial-use images and upload up to five to Drive.

    This intentionally does not promote items into the production vault. Each
    image and its provenance record is stored under private Drive quarantine.
    """
    query = str(query or "").strip()
    if not query or len(query) > 160:
        raise ValueError("Enter a search phrase between 1 and 160 characters.")
    token = session.get("google_drive_token") or {}
    if not token.get("access_token"):
        raise RuntimeError("Connect Google Drive in UNTRACED Settings first.")
    limit = max(1, min(int(max_items), MAX_RESULTS))

    import requests
    response = requests.get(
        API_URL,
        params={
            "q": query,
            "license": "cc0",
            "license_type": "commercial",
            "page_size": limit,
            "mature": "false",
            "filter_dead": "true",
        },
        headers={"User-Agent": "UNTRACED-AssetVault/1.0 (Openverse CC0 importer)"},
        timeout=25,
    )
    response.raise_for_status()
    payload = response.json()
    items = payload.get("results")
    if not isinstance(items, list):
        raise RuntimeError("Openverse returned an invalid image-search response.")

    root_id = ensure_folder("UNTRACED_ASSET_VAULT", "asset-vault/root", session, drive_config)
    quarantine_id = ensure_folder(
        "quarantine", "asset-vault/quarantine", session, drive_config, root_id
    )
    openverse_id = ensure_folder(
        "openverse", "asset-vault/quarantine/openverse", session, drive_config, quarantine_id
    )
    query_folder_id = ensure_folder(
        _slug(query), "asset-vault/quarantine/openverse/" + _slug(query),
        session, drive_config, openverse_id
    )

    records = []
    failures = []
    with __import__("tempfile").TemporaryDirectory(prefix="untraced-openverse-") as temp:
        temp_root = Path(temp)
        for item in items[:limit]:
            try:
                if str(item.get("license", "")).lower() != "cc0":
                    raise ValueError("Result is not explicitly marked CC0.")
                image_url = _https_url(item.get("url", ""), "image URL")
                landing_url = _https_url(item.get("foreign_landing_url", ""), "source page")
                license_url = _https_url(item.get("license_url", ""), "license URL")
                image_response = requests.get(
                    image_url,
                    headers={"User-Agent": "UNTRACED-AssetVault/1.0"},
                    timeout=30,
                    stream=True,
                )
                image_response.raise_for_status()
                content_type = image_response.headers.get("Content-Type", "").split(";")[0].lower()
                if content_type not in MIME_EXTENSIONS:
                    raise ValueError("Unsupported image content type: " + content_type)
                chunks = []
                total = 0
                for chunk in image_response.iter_content(64 * 1024):
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > MAX_IMAGE_BYTES:
                        raise ValueError("Image exceeds the 15 MiB safety limit.")
                    chunks.append(chunk)
                raw = b"".join(chunks)
                if not raw:
                    raise ValueError("Downloaded image is empty.")
                try:
                    with Image.open(io.BytesIO(raw)) as image:
                        image.verify()
                    with Image.open(io.BytesIO(raw)) as image:
                        width, height = image.size
                except (UnidentifiedImageError, OSError) as exc:
                    raise ValueError("Downloaded file is not a valid raster image.") from exc
                if width < 320 or height < 180:
                    raise ValueError("Image is too small for a reusable scene asset.")

                asset_id = _slug(item.get("id") or hashlib.sha256(landing_url.encode()).hexdigest()[:16])
                title = str(item.get("title") or asset_id)[:180]
                creator = str(item.get("creator") or "Unknown creator")[:180]
                extension = MIME_EXTENSIONS[content_type]
                filename = asset_id + extension
                local_path = temp_root / filename
                local_path.write_bytes(raw)
                digest = hashlib.sha256(raw).hexdigest()
                record = {
                    "asset_id": asset_id,
                    "title": title,
                    "creator": creator,
                    "query": query,
                    "source": "Openverse",
                    "source_url": landing_url,
                    "download_url": image_url,
                    "license_id": "CC0-1.0",
                    "license_url": license_url,
                    "license_version": str(item.get("license_version") or ""),
                    "license_check": "Openverse metadata says CC0; verify source page before production use.",
                    "attribution_required": False,
                    "width": width,
                    "height": height,
                    "mime_type": content_type,
                    "bytes": len(raw),
                    "sha256": digest,
                    "downloaded_at": datetime.now(timezone.utc).isoformat(),
                    "status": "quarantine_manual_review",
                }
                object_key = f"asset-vault/quarantine/openverse/{_slug(query)}/{filename}"
                record["drive_file_id"] = upload_file(
                    str(local_path), object_key, session, drive_config, query_folder_id
                )
                records.append(record)
            except Exception as exc:
                failures.append({
                    "id": str(item.get("id") or "")[:100],
                    "reason": f"{type(exc).__name__}: {str(exc)[:240]}",
                })

        manifest_path = temp_root / "OPENVERSE_ASSET_MANIFEST.json"
        manifest_path.write_text(json.dumps({
            "schema_version": 1,
            "source": "Openverse",
            "query": query,
            "status": "quarantine_manual_review",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "asset_count": len(records),
            "assets": records,
            "failures": failures,
        }, indent=2, ensure_ascii=False), encoding="utf-8")
        manifest_id = upload_file(
            str(manifest_path),
            f"asset-vault/quarantine/openverse/{_slug(query)}/OPENVERSE_ASSET_MANIFEST.json",
            session, drive_config, query_folder_id
        )

    return {
        "status": "uploaded_quarantine" if records else "no_assets_imported",
        "query": query,
        "uploaded": len(records),
        "failed": len(failures),
        "manifest_drive_file_id": manifest_id,
        "drive_folder_id": query_folder_id,
        "assets": records,
        "failures": failures,
    }

def seed_openverse_starter_library(session: dict, drive_config: dict[str, str]) -> dict:
    """Build a modest five-theme starter set; every result remains quarantined."""
    collections = []
    for query in STARTER_QUERIES:
        collections.append(import_openverse_to_drive(
            query, session, drive_config, max_items=3
        ))
    return {
        "status": "completed" if any(item["uploaded"] for item in collections) else "no_assets_imported",
        "queries": len(collections),
        "uploaded": sum(item["uploaded"] for item in collections),
        "failed": sum(item["failed"] for item in collections),
        "collections": collections,
    }
