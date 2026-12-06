"""Fail-closed importer for reusable 2D art bundles.

Downloads only an explicitly supplied pack page from a known source. A pack is
never production-ready until its exact license is identified and approved.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import mimetypes
import re
import shutil
import tempfile
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath
from typing import Any

from PIL import Image, UnidentifiedImageError

MAX_ARCHIVE_BYTES = 250 * 1024 * 1024
MAX_EXTRACTED_BYTES = 750 * 1024 * 1024
MAX_FILES = 5000
RASTER_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
VECTOR_EXTENSIONS = {".svg"}
IMAGE_EXTENSIONS = RASTER_EXTENSIONS | VECTOR_EXTENSIONS
ALLOWED_HOSTS = {
    "itch.io", "www.itch.io", "kenney.nl", "www.kenney.nl",
    "craftpix.net", "www.craftpix.net", "gameart2d.com", "www.gameart2d.com",
    "opengameart.org", "www.opengameart.org", "freepik.com", "www.freepik.com",
    "vecteezy.com", "www.vecteezy.com", "humaaans.com", "www.humaaans.com",
    "openpeeps.com", "www.openpeeps.com",
    "charactercreator.org", "www.charactercreator.org",
    "lemmasoft.renai.us", "spritecanvas.com", "www.spritecanvas.com",\n    "github.com", "www.github.com", "codeload.github.com", "raw.githubusercontent.com",
}
AUTO_APPROVED_LICENSES = {"CC0-1.0", "CC-BY-3.0", "CC-BY-4.0", "OGA-BY-3.0", "OGA-BY-4.0"}


class BundleImportError(ValueError):
    """Bundle cannot safely be imported."""


@dataclass
class LicenseFinding:
    license_id: str | None
    status: str
    evidence: str
    attribution_required: bool


class _PageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[str] = []
        self.text_parts: list[str] = []
        self.meta: dict[str, str] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag == "a" and values.get("href"):
            self.links.append(html.unescape(values["href"] or ""))
        if tag == "meta":
            key = (values.get("name") or values.get("property") or "").lower()
            value = values.get("content") or ""
            if key and value:
                self.meta[key] = html.unescape(value)

    def handle_data(self, data: str) -> None:
        if data.strip():
            self.text_parts.append(data.strip())


def _host(url: str) -> str:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise BundleImportError("Only HTTPS source and download URLs are accepted.")
    host = parsed.hostname.lower()
    if host not in ALLOWED_HOSTS and not host.endswith(".itch.zone") and not host.endswith(".itch.io"):
        raise BundleImportError(f"Source host is not allow-listed: {host}")
    return host


def _fetch(url: str, limit: int) -> bytes:
    _host(url)
    request = urllib.request.Request(url, headers={"User-Agent": "UNTRACED-AssetImporter/1.0"})
    with urllib.request.urlopen(request, timeout=25) as response:
        _host(response.geturl())
        data = response.read(limit + 1)
    if len(data) > limit:
        raise BundleImportError(f"Download exceeds the {limit}-byte safety limit.")
    return data


def detect_license(page_text: str, meta: dict[str, str] | None = None,
                   source_url: str = "") -> LicenseFinding:
    """Identify explicit license declarations; never infer from a site's brand."""
    meta = meta or {}
    combined = " ".join([page_text, *meta.values()])
    if re.search(r"non[- ]commercial|\bNC\b|no derivatives|\bND\b|personal use only", combined, re.I):
        return LicenseFinding(None, "rejected", "The page contains a non-commercial, no-derivatives, or personal-use-only restriction.", False)
    patterns = [
        (r"creative commons zero(?:\s*\(cc0\))?|\bcc0(?:-1\.0)?\b", "CC0-1.0", False),
        (r"creative commons attribution 4\.0|\bcc[- ]by[- ]4\.0\b|\bcc by 4\.0\b", "CC-BY-4.0", True),
        (r"creative commons attribution 3\.0|\bcc[- ]by[- ]3\.0\b|\bcc by 3\.0\b", "CC-BY-3.0", True),
        (r"oga[- ]by\s*4\.0", "OGA-BY-4.0", True),
        (r"oga[- ]by\s*3\.0", "OGA-BY-3.0", True),
        (r"creative commons attribution[- ]sharealike 4\.0|\bcc[- ]by[- ]sa[- ]4\.0\b", "CC-BY-SA-4.0", True),
        (r"creative commons attribution[- ]sharealike 3\.0|\bcc[- ]by[- ]sa[- ]3\.0\b", "CC-BY-SA-3.0", True),
    ]
    for pattern, license_id, attribution in patterns:
        if re.search(pattern, combined, re.I):
            status = "approved" if license_id in AUTO_APPROVED_LICENSES else "quarantine"
            return LicenseFinding(license_id, status, f"Explicit license declaration detected: {license_id}.", attribution)
    return LicenseFinding(None, "quarantine", "No exact, machine-verifiable license grant found on the pack page.", False)


def _safe_member(name: str) -> str:
    normalized = name.replace("\\", "/")
    path = PurePosixPath(normalized)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        raise BundleImportError(f"Unsafe archive path: {name}")
    if re.match(r"^[A-Za-z]:", normalized):
        raise BundleImportError(f"Drive-qualified archive path rejected: {name}")
    return str(path)


def _classify(path: str) -> str:
    lower = path.lower()
    if any(token in lower for token in ("background", "bg_", "/bg/", "parallax", "tileset")):
        return "background_candidate"
    if any(token in lower for token in ("walk", "run", "idle", "jump", "talk", "sprite", "character", "anim")):
        return "character_or_animation_candidate"
    if Path(path).suffix.lower() == ".svg":
        return "vector_pending_conversion"
    if Path(path).suffix.lower() in RASTER_EXTENSIONS:
        return "image_candidate"
    return "support_file"


def ingest_archive(archive_path: str | Path, output_root: str | Path,
                   metadata: dict[str, Any]) -> dict[str, Any]:
    """Safely extract a licensed ZIP bundle and write an auditable manifest."""
    license_id = str(metadata.get("license_id") or "")
    if license_id not in AUTO_APPROVED_LICENSES:
        raise BundleImportError(
            f"License {license_id or 'unknown'} is not auto-approved. "
            "Keep the pack quarantined and review its exact terms before production use."
        )
    source_url = str(metadata.get("source_url") or "")
    _host(source_url)
    archive = Path(archive_path)
    if archive.stat().st_size > MAX_ARCHIVE_BYTES:
        raise BundleImportError("Archive exceeds the maximum download size.")
    pack_id = re.sub(r"[^a-zA-Z0-9_-]+", "-", str(metadata.get("pack_id") or "asset-pack")).strip("-")[:80]
    if not pack_id:
        raise BundleImportError("A stable pack_id is required.")
    destination = Path(output_root).resolve() / pack_id
    if destination.exists():
        raise BundleImportError(f"Destination already exists; refusing to overwrite: {destination}")
    staging = Path(tempfile.mkdtemp(prefix="untraced-assets-"))
    files: list[dict[str, Any]] = []
    extracted_total = 0
    try:
        with zipfile.ZipFile(archive) as bundle:
            infos = [info for info in bundle.infolist() if not info.is_dir()]
            if len(infos) > MAX_FILES:
                raise BundleImportError("Archive contains too many files.")
            for info in infos:
                relative = _safe_member(info.filename)
                extracted_total += info.file_size
                if extracted_total > MAX_EXTRACTED_BYTES or info.file_size > MAX_EXTRACTED_BYTES:
                    raise BundleImportError("Expanded archive exceeds the extraction safety limit.")
                target = (staging / relative).resolve()
                if staging.resolve() not in target.parents:
                    raise BundleImportError(f"Archive path escapes staging directory: {relative}")
                target.parent.mkdir(parents=True, exist_ok=True)
                with bundle.open(info) as src, target.open("wb") as dst:
                    shutil.copyfileobj(src, dst)
                entry = {
                    "path": relative, "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
                    "media_type": mimetypes.guess_type(relative)[0] or "application/octet-stream",
                    "bytes": target.stat().st_size, "role_candidate": _classify(relative),
                }
                if Path(relative).suffix.lower() in RASTER_EXTENSIONS:
                    try:
                        with Image.open(target) as image:
                            image.verify()
                        with Image.open(target) as image:
                            entry.update({"width": image.width, "height": image.height,
                                          "has_alpha": "A" in image.getbands()})
                    except (UnidentifiedImageError, OSError) as exc:
                        raise BundleImportError(f"Invalid raster image: {relative}") from exc
                files.append(entry)
        if not any(Path(item["path"]).suffix.lower() in IMAGE_EXTENSIONS for item in files):
            raise BundleImportError("Archive contains no supported image assets.")
        now = datetime.now(timezone.utc).isoformat()
        attribution = license_id.startswith(("CC-BY", "OGA-BY"))
        pack = {
            "schema_version": 1, "pack_id": pack_id,
            "title": metadata.get("title") or pack_id,
            "source_url": source_url, "creator": metadata.get("creator") or "Unknown",
            "license_id": license_id, "license_status": "approved",
            "attribution_required": attribution,
            "attribution_text": metadata.get("attribution_text") or "",
            "license_evidence": metadata.get("license_evidence") or f"Explicit {license_id} declaration on source page.",
            "reviewed_at": now, "imported_at": now, "files": files,
            "animation_clips": {},
            "notes": [
                "Animation frame order, FPS and sprite-sheet grid are intentionally not guessed.",
                "Review visual style and character identity before production use.",
                "SVG files are catalogued but require rasterization before Pillow renderer use.",
            ],
        }
        if attribution and not pack["attribution_text"]:
            pack["attribution_text"] = (
                f'"{pack["title"]}" by {pack["creator"]}, {license_id}: {source_url}. '
                "Changes: imported/converted for UNTRACED."
            )
        (staging / "untraced_bundle_manifest.json").write_text(
            json.dumps(pack, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        destination.parent.mkdir(parents=True, exist_ok=True)
        staging.rename(destination)
        return {"status": "imported", "path": str(destination), "manifest": pack}
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise


def import_from_page(page_url: str, output_root: str | Path) -> dict[str, Any]:
    """Fetch a source page, inspect its license, locate a linked ZIP and import."""
    host = _host(page_url)
    page = _fetch(page_url, 5 * 1024 * 1024).decode("utf-8", errors="replace")
    parser = _PageParser()
    parser.feed(page)
    finding = detect_license(" ".join(parser.text_parts), parser.meta, page_url)
    if finding.status != "approved":
        raise BundleImportError(f"License gate: {finding.status}. {finding.evidence} No files were imported.")
    archive_links = []
    for link in parser.links:
        absolute = urllib.parse.urljoin(page_url, link)
        if urllib.parse.urlparse(absolute).path.lower().endswith(".zip"):
            try:
                download_host = _host(absolute)
            except BundleImportError:
                continue
            if download_host == host or download_host.endswith(".itch.zone"):
                archive_links.append(absolute)
    if not archive_links:
        raise BundleImportError(
            "No public ZIP link was found. Login-only forms and hidden download endpoints are not automated; "
            "use the local ZIP API after reviewing the pack license."
        )
    archive_data = _fetch(archive_links[0], MAX_ARCHIVE_BYTES)
    with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as handle:
        handle.write(archive_data)
        temporary = Path(handle.name)
    try:
        title = parser.meta.get("og:title") or parser.meta.get("title") or Path(urllib.parse.urlparse(page_url).path).name
        creator = parser.meta.get("author") or parser.meta.get("og:site_name") or host
        pack_id = re.sub(r"[^a-zA-Z0-9_-]+", "-", f"{host}-{title}").strip("-").lower()[:80]
        return ingest_archive(temporary, output_root, {
            "pack_id": pack_id, "title": title, "creator": creator,
            "source_url": page_url, "license_id": finding.license_id,
            "license_evidence": finding.evidence,
        })
    finally:
        temporary.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Import a licensed 2D art ZIP bundle into UNTRACED.")
    parser.add_argument("--url", required=True, help="HTTPS pack page URL from a supported source.")
    parser.add_argument("--output", default="assets/bundles", help="Bundle output directory.")
    args = parser.parse_args()
    try:
        result = import_from_page(args.url, args.output)
    except (BundleImportError, OSError, zipfile.BadZipFile) as exc:
        print(json.dumps({"status": "blocked", "reason": str(exc)}, indent=2))
        return 2
    print(json.dumps({"status": result["status"], "path": result["path"],
                      "license": result["manifest"]["license_id"],
                      "files": len(result["manifest"]["files"])}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
