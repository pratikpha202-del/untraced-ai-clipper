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
