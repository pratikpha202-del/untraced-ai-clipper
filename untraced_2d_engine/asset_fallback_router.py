"""Remote-first asset delivery; downloads are opt-in, never the default.

A source may be used remotely only when it explicitly permits embedding/streaming.
If remote use is unavailable, the default is to hand the missing motion to the
UNTRACED engine without downloading or storing third-party media. A separately
enabled, license-gated ZIP fallback remains available for operators who opt in.
"""
from __future__ import annotations

from itertools import islice
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request, urlopen
import zipfile
import re
import xml.etree.ElementTree as ET
from typing import Any, Callable, Iterable

from .asset_bundle_importer import BundleImportError, import_from_page

ITCH_CC0_RSS_URL = "https://itch.io/game-assets/free/tag-animation/tag-cc0.xml"


def discover_itch_cc0_pack_pages(scene_keywords, *, fetcher=None, limit: int = 12) -> list[str]:
    """Discover candidate pack pages from itch.io public RSS; this grants no license."""
    if limit < 1 or limit > 30:
        raise ValueError("limit must be between 1 and 30")
    keywords = [str(word).strip().lower() for word in scene_keywords if str(word).strip()]
    if fetcher is None:
        def fetcher(url):
            request = Request(url, headers={"User-Agent": "UNTRACED-AssetDiscovery/1.0"})
            with urlopen(request, timeout=15) as response:
                data = response.read(2 * 1024 * 1024 + 1)
            if len(data) > 2 * 1024 * 1024:
                raise ValueError("itch.io RSS feed exceeded the 2 MB safety limit")
            return data
    feed = ET.fromstring(fetcher(ITCH_CC0_RSS_URL))
    matches = []
    for item in feed.findall(".//item"):
        title = item.findtext("title") or ""
        description = item.findtext("description") or ""
        link = (item.findtext("link") or "").strip()
        parsed = urlparse(link)
        host = (parsed.hostname or "").lower()
        if parsed.scheme != "https" or not host.endswith(".itch.io") or not parsed.path.strip("/"):
            continue
        text = (title + " " + description).lower()
        score = sum(1 for keyword in keywords if keyword in text)
        if keywords and score == 0:
            continue
        matches.append((score, link))
    matches.sort(key=lambda item: (-item[0], item[1]))
    return list(dict.fromkeys(link for _, link in matches))[:limit]


def route_asset_delivery(
    remote_result: dict[str, Any] | None,
    candidate_pages: Iterable[str] | None,
    output_root: str | Path,
    *,
    importer: Callable[[str, str | Path], dict[str, Any]] = import_from_page,
    max_candidates: int = 8,
    scene_keywords: Iterable[str] = (),
    rss_fetcher=None,
    allow_download_fallback: bool = False,
    required_role: str | None = None,
    required_tags: Iterable[str] = (),
) -> dict[str, Any]:
    """Prefer permitted remote media; otherwise use native engine unless downloads are opted in."""
    if remote_result and remote_result.get("status") == "remote_ready":
        url = str(remote_result.get("url") or "").strip()
        if url.startswith("https://") and remote_result.get("embed_permitted") is True:
            return {"status": "remote_ready", "url": url, "storage_mode": "metadata_only"}
    if not allow_download_fallback:
        return {
            "status": "native_engine_or_asset_generation_required",
            "storage_mode": "no_third_party_media_imported",
            "download_skipped": True,
            "reason": "Remote embed/stream is unavailable or not permitted; download fallback is disabled by default.",
            "attempted": [],
        }
    if max_candidates < 1 or max_candidates > 25:
        raise ValueError("max_candidates must be between 1 and 25")
    if candidate_pages is None:
        candidate_pages = discover_itch_cc0_pack_pages(scene_keywords, fetcher=rss_fetcher, limit=max_candidates)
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
            if required_role:
                expected_roles = {
                    "background": "background_candidate",
                    "character": "character_or_animation_candidate",
                    "prop": "image_candidate",
                }
                if required_role not in expected_roles:
                    attempted.append({"url": page, "status": "rejected", "reason": "Unsupported required asset role."})
                    continue
                wanted = {str(tag).lower() for tag in required_tags}
                matching = []
                for entry in manifest.get("files", []):
                    path_tokens = set(re.findall(r"[a-z0-9]+", str(entry.get("path", "")).lower()))
                    if entry.get("role_candidate") != expected_roles[required_role]:
                        continue
                    score = len(wanted.intersection(path_tokens))
                    if not wanted or score:
                        matching.append({"path": entry.get("path"), "score": score})
                if not matching:
                    attempted.append({"url": page, "status": "imported_no_match", "reason": "Approved pack did not contain a file matching the required scene role/tags."})
                    continue
                manifest = dict(manifest)
                manifest["matched_files"] = matching
            return {
                "status": "downloaded_imported",
                "storage_mode": "local_bundle",
                "path": imported.get("path"),
                "manifest": manifest,
                "matched_files": manifest.get("matched_files", []),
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
