"""Validated private asset-vault manifests for reusable UNTRACED production assets.

This module validates provenance, commercial-use license evidence, safe paths and
content hashes. It does not download third-party assets or claim to execute a
vendor animation runtime. Runtime adapters must explicitly advertise support.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

APPROVED_COMMERCIAL_LICENSES = {
    "CC0-1.0", "CC-BY-3.0", "CC-BY-4.0", "OGA-BY-3.0", "OGA-BY-4.0",
    "OFL-1.1", "MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause",
}
ASSET_CATEGORIES = {
    "character", "character_rig", "background", "prop", "effect",
    "music", "sfx", "font", "animation_clip",
}
FORMATS = {
    "modular_png_json", "dragonbones", "spine", "live2d", "lottie",
    "layered_psd", "layered_png", "raster_image", "audio", "font_file",
}
RUNTIME_MODES = {
    "native_python", "dragonbones_adapter", "spine_adapter",
    "live2d_adapter", "lottie_adapter", "metadata_only",
}


class AssetVaultError(ValueError):
    """An asset pack is unsafe, incomplete, or not cleared for commercial use."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_file(root: Path, relative: str) -> Path:
    rel = Path(relative)
    if not relative or rel.is_absolute() or ".." in rel.parts:
        raise AssetVaultError(f"unsafe asset path: {relative}")
    path = (root / rel).resolve()
    if root.resolve() not in path.parents or not path.is_file():
        raise AssetVaultError(f"missing or escaped asset: {relative}")
    return path


def _https(value: str, field: str) -> str:
    parsed = urlparse(str(value or ""))
    if parsed.scheme != "https" or not parsed.netloc:
        raise AssetVaultError(f"{field} must be an HTTPS URL")
    return str(value)


def validate_asset_pack(pack_root: str | Path) -> dict[str, Any]:
    """Validate one immutable pack and return a normalized, hash-verified record."""
    root = Path(pack_root).expanduser().resolve()
    manifest_path = _safe_file(root, "untraced_asset_manifest.json")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AssetVaultError("asset manifest is not valid UTF-8 JSON") from exc
    if manifest.get("schema_version") != 1:
        raise AssetVaultError("unsupported asset manifest schema_version")
    pack_id = str(manifest.get("pack_id") or "")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{1,79}", pack_id):
        raise AssetVaultError("invalid pack_id")
    if manifest.get("license_status") != "approved":
        raise AssetVaultError("asset pack is not license-approved")
    license_id = str(manifest.get("license_id") or "")
    if license_id not in APPROVED_COMMERCIAL_LICENSES:
        raise AssetVaultError("license is not on the commercial-use allow-list")
    creator = str(manifest.get("creator") or "").strip()
    if not creator:
        raise AssetVaultError("creator is required")
    source_url = _https(manifest.get("source_url"), "source_url")
    license_url = _https(manifest.get("license_url"), "license_url")
    evidence_path = _safe_file(root, str(manifest.get("license_evidence_path") or ""))
    evidence_text = evidence_path.read_text(encoding="utf-8", errors="replace")
    if not evidence_text.strip():
        raise AssetVaultError("original license evidence is empty")
    files = manifest.get("files")
    if not isinstance(files, list) or not files:
        raise AssetVaultError("manifest must list at least one file")
    verified = []
    seen = set()
    for entry in files:
        if not isinstance(entry, dict):
            raise AssetVaultError("file entries must be objects")
        relative = str(entry.get("path") or "")
        if relative in seen:
            raise AssetVaultError(f"duplicate asset path: {relative}")
        seen.add(relative)
        path = _safe_file(root, relative)
        expected = str(entry.get("sha256") or "").lower()
        if not re.fullmatch(r"[a-f0-9]{64}", expected) or _sha256(path) != expected:
            raise AssetVaultError(f"asset hash mismatch: {relative}")
        category = str(entry.get("category") or "")
        fmt = str(entry.get("format") or "")
        if category not in ASSET_CATEGORIES or fmt not in FORMATS:
            raise AssetVaultError(f"unsupported asset category/format: {category}/{fmt}")
        runtime = str(entry.get("runtime_mode") or "metadata_only")
        if runtime not in RUNTIME_MODES:
            raise AssetVaultError(f"unsupported runtime_mode: {runtime}")
        verified.append({
            **entry, "path": relative, "category": category, "format": fmt,
            "runtime_mode": runtime, "absolute_path": str(path),
            "sha256": expected, "tags": sorted(set(str(x).lower() for x in entry.get("tags", []))),
        })
    rig = manifest.get("character_rig")
    if rig is not None:
        _validate_rig(rig, verified)
    return {
        "pack_id": pack_id, "creator": creator, "source_url": source_url,
        "license_id": license_id, "license_url": license_url,
        "attribution_required": bool(manifest.get("attribution_required")),
        "attribution_text": str(manifest.get("attribution_text") or ""),
        "files": verified, "character_rig": rig,
        "license_evidence_path": str(evidence_path),
    }


def _validate_rig(rig: Any, files: list[dict[str, Any]]) -> None:
    if not isinstance(rig, dict):
        raise AssetVaultError("character_rig must be an object")
    fmt = str(rig.get("format") or "")
    if fmt not in {"modular_png_json", "dragonbones", "spine", "live2d", "lottie", "layered_psd"}:
        raise AssetVaultError("unsupported character rig format")
    if not isinstance(rig.get("runtime_mode"), str) or rig["runtime_mode"] not in RUNTIME_MODES:
        raise AssetVaultError("character rig must declare an explicit runtime_mode")
    if fmt == "modular_png_json":
        parts = rig.get("parts")
        if not isinstance(parts, list) or not parts:
            raise AssetVaultError("modular rig must list separated body parts")
        known = {item["path"] for item in files}
        required = {"head", "torso"}
        names = {str(part.get("name") or "") for part in parts if isinstance(part, dict)}
        if not required.issubset(names):
            raise AssetVaultError("modular rig requires at least head and torso parts")
        for part in parts:
            if not isinstance(part, dict) or part.get("path") not in known:
                raise AssetVaultError("rig part must reference a verified pack file")
            pivot = part.get("pivot")
            if not isinstance(pivot, dict) or not all(isinstance(pivot.get(k), (int, float)) for k in ("x", "y")):
                raise AssetVaultError("each rig part requires numeric pivot x/y")
            if not isinstance(part.get("z_index"), int):
                raise AssetVaultError("each rig part requires integer z_index")
        for key in ("joints", "animations", "mouth_shapes", "blink"):
            if key in rig and not isinstance(rig[key], (list, dict)):
                raise AssetVaultError(f"rig {key} must be a list or object")


def find_assets(packs: list[dict[str, Any]], *, category: str, tags: list[str]) -> list[dict[str, Any]]:
    """Return exact best matches; ambiguity is explicit and never silently guessed."""
    if category not in ASSET_CATEGORIES:
        raise AssetVaultError(f"unsupported category: {category}")
    wanted = {str(tag).lower() for tag in tags}
    candidates = []
    for pack in packs:
        for asset in pack.get("files", []):
            if asset.get("category") != category:
                continue
            score = len(wanted.intersection(asset.get("tags", [])))
            if not wanted or score:
                candidates.append((score, pack, asset))
    if not candidates:
        return []
    best = max(item[0] for item in candidates)
    winners = [item for item in candidates if item[0] == best]
    if len(winners) > 1:
        raise AssetVaultError("ambiguous asset match; add specific tags or select a pack explicitly")
    score, pack, asset = winners[0]
    return [{**asset, "pack_id": pack["pack_id"], "license_id": pack["license_id"],
             "attribution_required": pack["attribution_required"],
             "attribution_text": pack["attribution_text"], "match_score": score}]
