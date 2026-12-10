"""Import explicitly licensed 2D asset bundles into the user's private Google Drive.

This runs inside the authenticated Streamlit session so the user's Drive OAuth
token never leaves the app or enters GitHub Actions, environment logs or files.
Imported packs remain in quarantine until a human checks visual style and rig
readiness; license approval alone is not visual/production approval.
"""
from __future__ import annotations

import tempfile
from pathlib import Path, PurePosixPath
from typing import Any

from services.google_drive import ensure_folder, upload_file
from untraced_2d_engine.asset_bundle_importer import import_from_page


def import_pack_to_drive(page_url: str, session: dict,
                         drive_config: dict[str, str]) -> dict[str, Any]:
    """Download, license-gate, safely unpack, and upload one pack to private Drive.

    Stable appProperties keys make retries idempotent. Folder hierarchy and
    source paths are retained. Nothing is uploaded unless the existing importer
    accepts the exact page license and archive.
    """
    if not page_url.strip():
        raise ValueError("Enter the public asset pack page URL.")
    token = session.get("google_drive_token") or {}
    if not token.get("access_token"):
        raise RuntimeError("Connect Google Drive in UNTRACED Settings first.")

    with tempfile.TemporaryDirectory(prefix="untraced-drive-assets-") as temp:
        imported = import_from_page(page_url.strip(), Path(temp) / "staged")
        manifest = imported["manifest"]
        pack_id = str(manifest["pack_id"])
        root_id = ensure_folder(
            "UNTRACED_ASSET_VAULT", "asset-vault/root", session, drive_config
        )
        quarantine_id = ensure_folder(
            "quarantine", "asset-vault/quarantine", session, drive_config, root_id
        )
        pack_folder_id = ensure_folder(
            pack_id, f"asset-vault/quarantine/{pack_id}", session,
            drive_config, quarantine_id
        )
        uploaded: list[str] = []
        local_root = Path(imported["path"])
        folder_ids: dict[str, str] = {"": pack_folder_id}
        for entry in manifest["files"]:
            relative = PurePosixPath(entry["path"])
            parent_parts = relative.parts[:-1]
            parent_key = "/".join(parent_parts)
            current_id = pack_folder_id
            accumulated: list[str] = []
            for part in parent_parts:
                accumulated.append(part)
                key = "/".join(accumulated)
                if key not in folder_ids:
                    folder_ids[key] = ensure_folder(
                        part, f"asset-vault/quarantine/{pack_id}/{key}",
                        session, drive_config, current_id
                    )
                current_id = folder_ids[key]
            file_path = local_root.joinpath(*relative.parts)
            uploaded.append(upload_file(
                str(file_path),
                f"asset-vault/quarantine/{pack_id}/{entry['path']}",
                session, drive_config, current_id
            ))

        manifest_path = local_root / "untraced_bundle_manifest.json"
        uploaded.append(upload_file(
            str(manifest_path),
            f"asset-vault/quarantine/{pack_id}/untraced_bundle_manifest.json",
            session, drive_config, pack_folder_id
        ))
        evidence_path = local_root / "LICENSE_EVIDENCE.txt"
        evidence_path.write_text(
            "License evidence snapshot (not a substitute for the full license text)\n"
            f"Source: {manifest.get('source_url', '')}\n"
            f"Creator: {manifest.get('creator', '')}\n"
            f"License: {manifest.get('license_id', '')}\n"
            f"Evidence: {manifest.get('license_evidence', '')}\n"
            f"Attribution required: {manifest.get('attribution_required', False)}\n"
            f"Attribution: {manifest.get('attribution_text', '')}\n",
            encoding="utf-8"
        )
        uploaded.append(upload_file(
            str(evidence_path),
            f"asset-vault/quarantine/{pack_id}/LICENSE_EVIDENCE.txt",
            session, drive_config, pack_folder_id
        ))
        return {
            "status": "uploaded_quarantine",
            "pack_id": pack_id,
            "title": manifest.get("title", pack_id),
            "license_id": manifest["license_id"],
            "files_uploaded": len(uploaded),
            "drive_folder_id": pack_folder_id,
            "source_url": manifest["source_url"],
            "attribution_required": manifest.get("attribution_required", False),
            "attribution_text": manifest.get("attribution_text", ""),
        }
