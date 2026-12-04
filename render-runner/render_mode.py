"""Fail-closed selection of UNTRACED render modes."""
def resolve_render_mode(production: dict) -> str:
    """Select owned rig rendering when a complete manifest is supplied."""
    animation_project = production.get("animation_project")
    animation_assets = production.get("animation_assets")
    complete = (
        isinstance(animation_project, dict)
        and isinstance(animation_project.get("scenes"), list)
        and bool(animation_project["scenes"])
        and isinstance(animation_assets, dict)
        and bool(animation_assets)
    )
    if production.get("animation_required") is True and not complete:
        raise ValueError(
            "This project requires owned 2D animation, but its animation_project/animation_assets "
            "manifest is incomplete. Refusing slideshow fallback."
        )
    return "owned_2d_animation" if complete else "legacy_slideshow"
