"""Fail-closed selection of UNTRACED render modes."""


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
    has_rig_assets = isinstance(animation_assets, dict) and bool(animation_assets)
    if has_rig_assets:
        return False
    bible = production.get("character_bible")
    characters = bible.get("characters") if isinstance(bible, dict) else None
    generation = production.get("character_asset_generation") or {}
    return (
        isinstance(characters, list) and bool(characters)
        and generation.get("status") not in {"ready", "queued", "generating", "in_progress"}
    )


def resolve_render_mode(production: dict, *, allow_legacy_slideshow: bool = False) -> str:
    """Select an owned animated renderer; legacy still-image rendering is opt-in only."""
    if not isinstance(production, dict):
        raise ValueError("Production render payload must be an object.")

    animation_project = production.get("animation_project")
    animation_assets = production.get("animation_assets")
    has_scenes = (
        isinstance(animation_project, dict)
        and isinstance(animation_project.get("scenes"), list)
        and bool(animation_project["scenes"])
    )
    image_less = has_scenes and animation_project.get("image_less_mode") is True
    rig_assets = isinstance(animation_assets, dict) and bool(animation_assets)

    if has_scenes and (image_less or rig_assets):
        if image_less and rig_assets:
            raise ValueError("Image-less animation must not include external rig assets.")
        return "owned_2d_animation"

    if allow_legacy_slideshow and not production.get("animation_required"):
        return "legacy_slideshow"

    raise ValueError(
        "No complete owned 2D animation manifest is available. "
        "A scene-image slideshow is disabled; prepare animation_project plus "
        "animation_assets (or an explicit image_less_mode project) before rendering."
    )
