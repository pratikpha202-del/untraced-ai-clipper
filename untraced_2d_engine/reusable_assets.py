"""Local reusable asset catalog for repeatable, license-aware 2D production.

The catalog never downloads assets or calls an external service. Assets are copied
into a project-owned library by the user/tooling, then indexed with provenance so
they can be reused safely across stories and batch renders.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Iterable

SCHEMA_VERSION = 1
CATEGORIES = {"character", "pose", "expression", "background", "prop", "texture", "audio", "effect"}
LICENSES = {
    "CC0", "CC-BY", "CC-BY-SA", "CC-BY-NC", "OFL", "PUBLIC-DOMAIN",
    "USER-CREATED", "PROJECT-OWNED",
}


class AssetCatalogError(ValueError):
    """Raised when an asset or its provenance is unsafe or incomplete."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class ReusableAssetCatalog:
    """A small JSON-backed index of local assets with license provenance."""

    def __init__(self, root: str | Path, manifest_name: str = "asset_catalog.json") -> None:
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.manifest_path = (self.root / manifest_name).resolve()
        if self.root not in self.manifest_path.parents:
            raise AssetCatalogError("manifest must live inside the catalog root")
        if self.manifest_path.exists():
            self.data = json.loads(self.manifest_path.read_text(encoding="utf-8"))
            if self.data.get("schema_version") != SCHEMA_VERSION:
                raise AssetCatalogError("unsupported asset catalog schema version")
            if not isinstance(self.data.get("assets"), list):
                raise AssetCatalogError("catalog assets must be a list")
        else:
            self.data: dict[str, Any] = {"schema_version": SCHEMA_VERSION, "assets": []}

    def _asset_path(self, relative_path: str) -> Path:
        candidate = (self.root / relative_path).resolve()
        if self.root not in candidate.parents or candidate == self.manifest_path:
            raise AssetCatalogError("asset path must remain inside the catalog root")
        if not candidate.is_file():
            raise AssetCatalogError(f"asset file does not exist: {relative_path}")
        return candidate

    def register(
        self,
        asset_id: str,
        relative_path: str,
        category: str,
        license_id: str,
        *,
        source: str = "",
        attribution: str = "",
        tags: Iterable[str] = (),
    ) -> dict[str, Any]:
        """Index one existing local file; never fetch or infer its license."""
        asset_id = asset_id.strip()
        category = category.strip().lower()
        license_id = license_id.strip().upper()
        if not asset_id or any(ch.isspace() for ch in asset_id):
            raise AssetCatalogError("asset_id must be a non-empty token")
        if category not in CATEGORIES:
            raise AssetCatalogError(f"unsupported category: {category}")
        if license_id not in LICENSES:
            raise AssetCatalogError("license must be explicitly verified before registration")
        if license_id in {"CC-BY", "CC-BY-SA", "CC-BY-NC", "OFL"} and not attribution.strip():
            raise AssetCatalogError(f"attribution is required for {license_id}")
        path = self._asset_path(relative_path)
        if any(item["asset_id"] == asset_id for item in self.data["assets"]):
            raise AssetCatalogError(f"duplicate asset_id: {asset_id}")
        record = {
            "asset_id": asset_id,
            "path": path.relative_to(self.root).as_posix(),
            "category": category,
            "license": license_id,
            "source": source.strip(),
            "attribution": attribution.strip(),
            "tags": sorted({str(tag).strip().lower() for tag in tags if str(tag).strip()}),
            "sha256": _sha256(path),
        }
        self.data["assets"].append(record)
        self.save()
        return record

    def find(self, category: str | None = None, tags: Iterable[str] = ()) -> list[dict[str, Any]]:
        """Return reusable records matching every requested tag."""
        wanted = {str(tag).strip().lower() for tag in tags if str(tag).strip()}
        return [
            dict(item) for item in self.data["assets"]
            if (category is None or item["category"] == category.lower())
            and wanted.issubset(set(item.get("tags", [])))
        ]

    def validate(self, *, verify_hashes: bool = True) -> list[str]:
        """Return catalog integrity errors without mutating any source asset."""
        errors: list[str] = []
        seen: set[str] = set()
        for item in self.data["assets"]:
            asset_id = item.get("asset_id", "")
            if not asset_id or asset_id in seen:
                errors.append(f"duplicate or empty asset id: {asset_id!r}")
                continue
            seen.add(asset_id)
            try:
                path = self._asset_path(item["path"])
            except (AssetCatalogError, KeyError) as exc:
                errors.append(f"{asset_id}: {exc}")
                continue
            if verify_hashes and _sha256(path) != item.get("sha256"):
                errors.append(f"{asset_id}: file hash changed; re-review provenance")
        return errors

    def save(self) -> None:
        self.manifest_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.manifest_path.with_suffix(self.manifest_path.suffix + ".tmp")
        temporary.write_text(json.dumps(self.data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        temporary.replace(self.manifest_path)
