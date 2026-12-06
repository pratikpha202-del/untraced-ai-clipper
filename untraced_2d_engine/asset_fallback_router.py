"""Remote-first asset delivery with a license-gated download fallback.

Candidate page URLs must come from the scene asset discovery/search stage. This
module never crawls arbitrary websites, bypasses logins, or guesses download URLs.
"""
from __future__ import annotations

from itertools import islice
from pathlib import Path
import zipfile
from typing import Any, Callable, Iterable

from .asset_bundle_importer import BundleImportError, import_from_page


def route_asset_delivery(
    remote_result: dict[str, Any] | None,
    candidate_pages: Iterable[str],
    output_root: str | Path,
    *,
    importer: Callable[[str, str | Path], dict[str, Any]] = import_from_page,
    max_candidates: int = 8,
) -> dict[str, Any]:
    """Use a permitted remote stream first, otherwise import the first licensed public ZIP."""
    if remote_result and remote_result.get("status") == "remote_ready":
        url = str(remote_result.get("url") or "").strip()
        if url.startswith("https://") and remote_result.get("embed_permitted") is True:
            return {"status": "remote_ready", "url": url, "storage_mode": "metadata_only"}
    if max_candidates < 1 or max_candidates > 25:
        raise ValueError("max_candidates must be between 1 and 25")
    attempted: list[dict[str, str]] = []
    for page in islice(candidate_pages, max_candidates):
        if not isinstance(page, str) or not page.startswith("https://"):
            attempted.append({"url": str(page), "status": "rejected", "reason": "Only explicit HTTPS pack pages are accepted."})
            continue
        try:
            imported = importer(page, output_root)
            manifest = imported.get("manifest") or {}
            if imported.get("status") != "imported" or manifest.get("license_status") != "approved":
                attempted.append({"url": page, "status": "quarantined", "reason": "Importer did not return an approved pack."})
                continue
            return {
                "status": "downloaded_imported",
                "storage_mode": "local_bundle",
                "path": imported.get("path"),
                "manifest": manifest,
                "needs_visual_style_qc": True,
                "attempted": attempted,
            }
        except (BundleImportError, OSError, ValueError, zipfile.BadZipFile) as exc:
            attempted.append({"url": page, "status": "blocked", "reason": str(exc)[:500]})
    return {
        "status": "native_engine_or_asset_generation_required",
        "storage_mode": "no_third_party_media_imported",
        "reason": "No remote embed was permitted and no candidate pack passed the exact license/public-download gate.",
        "attempted": attempted,
    }
