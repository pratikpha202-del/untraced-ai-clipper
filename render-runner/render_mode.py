"""Fail-closed selection of UNTRACED render modes."""

from datetime import datetime, timezone


def needs_character_asset_stage(production: dict) -> bool:
    """Return true only when a script-driven character pack can safely precede rig authoring."""
    if not isinstance(production, dict):
        return False
    if isinstance(production.get("production"), dict) and "character_bible" not in production:
        production = production["production"]
    animation_project = production.get("animation_project")
    if isinstance(animation_project, dict) and animation_project.get("image_less_mode") is True:
        return False
    animation_assets = production.get("animation_assets")
    animation_drive_assets = production.get("animation_drive_assets")
    has_rig_assets = (isinstance(animation_assets, dict) and bool(animation_assets)) or (isinstance(animation_drive_assets, dict) and bool(animation_drive_assets))
    if has_rig_assets:
        return False
    bible = production.get("character_bible")
    characters = bible.get("characters") if isinstance(bible, dict) else None
    generation = production.get("character_asset_generation") or {}
    if not isinstance(characters, list) or not characters:
        return False
    status = str(generation.get("status") or "").lower()
    if status == "ready":
        return False
    if status == "paused_daily_neuron_limit":
        paused_at = str(generation.get("paused_at") or "")
        try:
            paused_date = datetime.fromisoformat(paused_at.replace("Z", "+00:00")).astimezone(timezone.utc).date()
        except (TypeError, ValueError):
            # Missing/invalid pause timestamp: fail closed for the current run.
            return False
        return paused_date < datetime.now(timezone.utc).date()
    # in_progress is intentionally resumable: per-file Drive checkpoints prevent
    # regenerating any already saved reference or rig part after an interrupted run.
    return True


def is_documentary_mode(production: dict) -> bool:
    """Keep narrator-only slideshow mode from overriding explicit character animation."""
    if not isinstance(production, dict):
        return False
    auto_authoring = production.get("animation_auto_authoring") or {}
    has_character_animation = (
        auto_authoring.get("enabled") is True
        or isinstance(production.get("animation_project"), dict)
        or bool(production.get("animation_scene_authoring"))
        or any(
            isinstance(scene, dict) and (
                bool(scene.get("characters"))
                or any(
                    isinstance(line, dict) and str(line.get("text") or "").strip()
                    for line in (scene.get("dialogues") or [])
                )
            )
            for scene in (production.get("scenes") or [])
        )
    )
    if has_character_animation:
        return False
    return (
        production.get("narrator_only") is True
        or str(production.get("content_mode") or "").strip().lower()
        in {"documentary", "informational", "narrator_only"}
    )


def resolve_render_mode(production: dict, *, allow_legacy_slideshow: bool = False) -> str:
    """Select an owned animated renderer; legacy still-image rendering is opt-in only."""
    if not isinstance(production, dict):
        raise ValueError("Production render payload must be an object.")

    animation_project = production.get("animation_project")
    animation_assets = production.get("animation_assets")
    animation_drive_assets = production.get("animation_drive_assets")
    has_scenes = (
        isinstance(animation_project, dict)
        and isinstance(animation_project.get("scenes"), list)
        and bool(animation_project["scenes"])
    )
    image_less = has_scenes and animation_project.get("image_less_mode") is True
    rig_assets = (isinstance(animation_assets, dict) and bool(animation_assets)) or (isinstance(animation_drive_assets, dict) and bool(animation_drive_assets))

    if has_scenes and (image_less or rig_assets):
        if image_less and rig_assets:
            raise ValueError("Image-less animation must not include external rig assets.")
        return "owned_2d_animation"

    if allow_legacy_slideshow and not production.get("animation_required"):
        return "legacy_slideshow"

    raise ValueError(
        "No complete owned 2D animation manifest is available. "
        "A scene-image slideshow is disabled; prepare animation_project plus "
        "animation_assets / animation_drive_assets (or an explicit image_less_mode project) before rendering."
    )
