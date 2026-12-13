"""Safe path handling for user-supplied animation asset maps."""
from pathlib import Path, PurePosixPath


def safe_asset_destination(root: Path, relative: str) -> Path:
    """Resolve a POSIX relative asset path without allowing traversal or absolute paths."""
    if not isinstance(relative, str) or not relative or "\\" in relative:
        raise ValueError("Animation asset paths must be non-empty POSIX relative paths.")
    path = PurePosixPath(relative)
    if path.is_absolute() or any(part in ("", ".", "..") for part in path.parts):
        raise ValueError(f"Unsafe animation asset path: {relative}")
    if len(relative) > 240:
        raise ValueError("Animation asset path is too long.")
    destination = (root / Path(*path.parts)).resolve()
    if root.resolve() not in destination.parents:
        raise ValueError(f"Animation asset escapes the project folder: {relative}")
    return destination


def download_private_drive_character_asset(
    *,
    worker_url: str,
    token: str,
    project_id: str,
    user_id: str,
    character_id: str,
    asset_type: str,
    asset_name: str,
    expected_sha256: str,
    destination: Path,
    session,
) -> Path:
    """Restore one owner-scoped, QC-checkpointed character asset from private Drive."""
    import hashlib
    import re

    if not worker_url or not token or not project_id or not user_id or not character_id:
        raise ValueError("Private character asset download requires worker, token and project identity.")
    if asset_type not in {"reference", "rig_part", "manifest"}:
        raise ValueError("Unsupported private character asset type.")
    if not asset_name or len(asset_name) > 80 or "/" in asset_name or "\\" in asset_name:
        raise ValueError("Invalid private character asset name.")
    if not re.fullmatch(r"[a-f0-9]{64}", str(expected_sha256 or "")):
        raise ValueError("A valid SHA-256 checkpoint is required for every private character asset.")
    response = session.get(
        worker_url.rstrip("/") + "/render-character-asset",
        headers={"Authorization": "Bearer " + token, "Accept": "application/octet-stream"},
        params={
            "project_id": project_id, "user_id": user_id,
            "character_id": character_id, "asset_type": asset_type,
            "asset_name": asset_name, "purpose": "render",
        },
        timeout=(30, 180),
    )
    if not response.ok or not response.content:
        try:
            detail = str(response.json().get("error") or response.status_code)
        except Exception:
            detail = str(response.status_code)
        raise RuntimeError("Private character asset download failed: " + detail)
    content = bytes(response.content)
    actual = hashlib.sha256(content).hexdigest()
    header_hash = str(response.headers.get("x-content-sha256") or "")
    if actual != expected_sha256 or (header_hash and header_hash != actual):
        raise RuntimeError("Private character asset SHA-256 checkpoint mismatch.")
    content_type = str(response.headers.get("content-type") or "").split(";", 1)[0].lower()
    expected_type = "application/json" if asset_type == "manifest" else "image/png"
    if content_type and content_type != expected_type:
        raise RuntimeError("Private character asset MIME type does not match its checkpoint.")
    if asset_type == "manifest":
        import json
        try:
            manifest = json.loads(content.decode("utf-8"))
        except Exception as exc:
            raise RuntimeError("Private character rig manifest is not valid JSON.") from exc
        if not isinstance(manifest, dict) or manifest.get("identity_lock") is not True:
            raise RuntimeError("Private character rig manifest is missing its identity lock.")
    else:
        if not content.startswith(bytes((137, 80, 78, 71, 13, 10, 26, 10))):
            raise RuntimeError("Private character rig image is not a PNG.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(content)
    return destination



def build_private_character_asset_map(character_assets: dict, *, character_ids: set[str] | None = None) -> dict[str, dict[str, str]]:
    """Build renderer descriptors only from complete, privately checkpointed rig packs, including preview-only packs with deferred visual QC."""
    from untraced_2d_engine.character_asset_pipeline import REQUIRED_CHARACTER_ASSET_PARTS

    if not isinstance(character_assets, dict):
        raise ValueError("Saved private character asset checkpoints are required.")
    selected = character_ids if character_ids is not None else set(character_assets)
    if not selected:
        raise ValueError("At least one scene-referenced character rig is required.")
    result: dict[str, dict[str, str]] = {}
    for character_id in sorted(selected):
        if not isinstance(character_id, str) or not character_id or len(character_id) > 64:
            raise ValueError("Scene character IDs must be non-empty safe identifiers.")
        pack = character_assets.get(character_id)
        if not isinstance(pack, dict) or pack.get("status") not in {"ready", "manual_review"}:
            raise ValueError(f"Character rig {character_id} is not fully checkpointed for preview rendering.")
        reference = pack.get("reference") or {}
        manifest = pack.get("manifest") or {}
        parts = pack.get("rig_parts") or {}
        if not reference.get("drive_file_id") or not manifest.get("drive_file_id"):
            raise ValueError(f"Character rig {character_id} is missing its private reference or manifest checkpoint.")
        entries = [
            ("reference", "character_reference", reference, "character_reference.png"),
            ("manifest", "character_asset_manifest", manifest, "character_asset_manifest.json"),
        ]
        for part_id in REQUIRED_CHARACTER_ASSET_PARTS:
            record = parts.get(part_id) if isinstance(parts, dict) else None
            if not isinstance(record, dict) or not record.get("drive_file_id"):
                raise ValueError(f"Character rig {character_id} is missing private part checkpoint {part_id}.")
            entries.append(("rig_part", part_id, record, part_id + ".png"))
        for asset_type, asset_name, record, filename in entries:
            digest = str(record.get("sha256") or "")
            if len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest):
                raise ValueError(f"Character rig {character_id} has an invalid SHA-256 checkpoint for {asset_name}.")
            relative = f"characters/{character_id}/{filename}"
            if relative in result:
                raise ValueError("Private character asset path collision.")
            result[relative] = {
                "character_id": character_id,
                "asset_type": asset_type,
                "asset_name": asset_name,
                "sha256": digest,
            }
    if len(result) > 250:
        raise ValueError("Private character asset count exceeds the 250-file render limit.")
    return result


def attach_private_character_manifests(
    animation_project: dict,
    private_drive_assets: dict[str, dict[str, str]],
    asset_root: Path,
) -> dict:
    """Attach structurally verified private rig manifests to the owned preview renderer."""
    import copy
    import json

    if not isinstance(animation_project, dict):
        raise ValueError("Animation project must be an object.")
    project = copy.deepcopy(animation_project)
    characters = dict(project.get("characters") or {})
    manifest_descriptors = [
        (relative, spec) for relative, spec in private_drive_assets.items()
        if isinstance(spec, dict) and spec.get("asset_type") == "manifest"
    ]
    for relative, spec in manifest_descriptors:
        character_id = str(spec.get("character_id") or "")
        manifest_path = safe_asset_destination(asset_root, relative)
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise ValueError(f"Character {character_id} private rig manifest could not be parsed.") from exc
        visual_qc = manifest.get("visual_qc") or {} if isinstance(manifest, dict) else {}
        visual_qc_accepted = (
            visual_qc.get("status") in {"passed", "deferred", "manual_review"}
            or (visual_qc.get("status") == "skipped"
                and visual_qc.get("reason") == "disabled_by_user"
                and visual_qc.get("automated") is False
                and (manifest.get("rig_layout") or {}).get("visual_qc_required") is False)
        )
        if (not isinstance(manifest, dict) or manifest.get("character_id") != character_id
                or manifest.get("identity_lock") is not True
                or not visual_qc_accepted
                or not isinstance(manifest.get("rig"), list) or not manifest["rig"]
                or not isinstance(manifest.get("ik_chains"), list)):
            raise ValueError(f"Character {character_id} manifest is not a structurally valid locked rig or an accepted QC checkpoint.")
        # The rig must be cryptographically tied to the exact canonical reference
        # checkpoint for this character. This prevents a valid rig pack from being
        # accidentally paired with another character's reference image.
        reference_descriptor = private_drive_assets.get(f"characters/{character_id}/character_reference.png")
        reference_sha256 = str(manifest.get("reference_sha256") or "")
        if (not isinstance(reference_descriptor, dict)
                or reference_descriptor.get("character_id") != character_id
                or reference_descriptor.get("asset_type") != "reference"
                or len(reference_sha256) != 64
                or reference_descriptor.get("sha256") != reference_sha256):
            raise ValueError(
                f"Character {character_id} canonical reference does not match its locked rig manifest."
            )
        expected_parts = {item.get("id"): item for item in manifest.get("assets", []) if isinstance(item, dict)}
        rig = copy.deepcopy(manifest["rig"])
        for part in rig:
            part_id = str(part.get("id") or "")
            constraints = part.get("constraints") or {}
            asset_id = part_id if part_id in expected_parts else ("torso" if constraints.get("helper_anchor") else "")
            if (not asset_id or asset_id not in expected_parts or not part.get("asset")
                    or Path(str(part["asset"])).name != expected_parts[asset_id].get("filename")):
                raise ValueError(f"Character {character_id} rig part {part_id} does not match its manifest asset.")
            asset_path = f"characters/{character_id}/{expected_parts[asset_id]['filename']}"
            descriptor = private_drive_assets.get(asset_path)
            if (not isinstance(descriptor, dict) or descriptor.get("character_id") != character_id
                    or descriptor.get("asset_type") != "rig_part"
                    or descriptor.get("asset_name") != asset_id
                    or descriptor.get("sha256") != expected_parts[asset_id].get("sha256")):
                raise ValueError(f"Character {character_id} rig part {part_id} is missing its verified Drive descriptor.")
            part["asset"] = asset_path
            # Preserve locally derived blink/lip drawings from the approved base
            # eye/mouth layers. Only the three fixed expression filenames are
            # accepted, and each must already exist inside this render workspace.
            previous = characters.get(character_id) or {}
            previous_parts = {
                str(item.get("id")): item for item in (previous.get("rig") or [])
                if isinstance(item, dict)
            }
            prior_part = previous_parts.get(part_id) or {}
            prior_states = prior_part.get("states") or {}
            allowed_states = (
                {"open", "closed"} if part_id == "eyes"
                else {"closed", "half", "open"} if part_id == "mouth"
                else set()
            )
            if part_id in {"eyes", "mouth"} and isinstance(prior_states, dict):
                if not set(prior_states).issubset(allowed_states):
                    raise ValueError(f"Character {character_id} has unsupported derived {part_id} states.")
                checked_states = {}
                for state_name, state_path in prior_states.items():
                    relative_state = str(state_path or "")
                    expected_names = {
                        "eyes": {"eyes_closed.png", "eyes.png"},
                        "mouth": {"mouth.png", "mouth_half.png", "mouth_open.png"},
                    }[part_id]
                    if (Path(relative_state).parent.as_posix() != f"characters/{character_id}"
                            or Path(relative_state).name not in expected_names):
                        raise ValueError(f"Character {character_id} has an unsafe derived {part_id} state path.")
                    state_file = safe_asset_destination(asset_root, relative_state)
                    if not state_file.is_file():
                        raise ValueError(f"Character {character_id} derived {part_id} state is missing: {relative_state}")
                    checked_states[state_name] = relative_state
                if checked_states:
                    part["states"] = checked_states
                    part["transition_seconds"] = float(prior_part.get("transition_seconds", 0.08))
        characters[character_id] = {
            "display_name": character_id,
            "identity_lock": True,
            "rig": rig,
            "ik_chains": copy.deepcopy(manifest["ik_chains"]),
        }
    used_ids = {
        str(sprite.get("character_id"))
        for scene in project.get("scenes", [])
        for sprite in (scene.get("sprites") or [])
        if isinstance(sprite, dict) and sprite.get("character_id")
    }
    missing = sorted(used_ids - set(characters))
    if missing:
        raise ValueError("Animation scenes reference characters without a verified private rig: " + ", ".join(missing))
    project["characters"] = characters
    return project
