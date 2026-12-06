"""Resolve and validate external artifact run directories (AGENTS.md, "Artifacts").

CRAP collections, verification evidence and review records live outside the checkout:

    ~/.local/state/agent-workflows/curia-mcp-<key>/<run-id>/{crap,verification,reviews,logs,scratch}

``<key>`` is the first 12 hex digits of the SHA-256 of this checkout's real path, so two checkouts never share runs.
A run directory is a direct child of that approved root and lies outside the checkout after resolving symlinks.
Directories are created with mode 0700.

    python tools/artifacts.py root                 # print the approved root (created if absent)
    python tools/artifacts.py run [ARTIFACT_DIR]   # print the canonical run directory (a fresh one if empty)

Standard library only, so it runs before ``make setup``.
"""

from __future__ import annotations

import hashlib
import secrets
import sys
import time
from pathlib import Path

CHECKOUT = Path(__file__).resolve().parent.parent
SUBDIRS = ("crap", "verification", "reviews", "logs", "scratch")


class ArtifactError(Exception):
    """A path the approved artifact policy refuses."""


def project_key(checkout: Path = CHECKOUT) -> str:
    digest = hashlib.sha256(str(checkout.resolve()).encode()).hexdigest()
    return f"curia-mcp-{digest[:12]}"


def approved_root(checkout: Path = CHECKOUT, home: Path | None = None) -> Path:
    return (home or Path.home()) / ".local/state/agent-workflows" / project_key(checkout)


def is_within(parent: Path, child: Path) -> bool:
    return child == parent or parent in child.parents


def _private_mkdir(path: Path) -> None:
    path.mkdir(mode=0o700)
    path.chmod(0o700)


def ensure_root(checkout: Path = CHECKOUT, home: Path | None = None) -> Path:
    """Return the approved root, creating it (mode 0700) if absent. It must be a real directory outside the checkout."""
    root = approved_root(checkout, home)
    if not root.exists() and not root.is_symlink():
        root.parent.mkdir(parents=True, exist_ok=True)
        _private_mkdir(root)
    if root.is_symlink() or not root.is_dir():
        raise ArtifactError(f"approved artifact root {root} must be a directory, not a symlink")
    resolved = root.resolve()
    if resolved != root:
        raise ArtifactError(f"approved artifact root {root} must be canonical (resolves to {resolved})")
    if is_within(checkout.resolve(), resolved):
        raise ArtifactError(f"approved artifact root {root} is inside the checkout")
    return resolved


def resolve_run(requested: str, checkout: Path = CHECKOUT, home: Path | None = None) -> Path:
    """Return the canonical run directory for ``requested`` (empty: a fresh one), with its standard subfolders."""
    root = ensure_root(checkout, home)
    if requested:
        run = _existing_or_new_run(Path(requested), root)
    else:
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        run = root / f"run-{stamp}-{secrets.token_hex(3)}"
        _private_mkdir(run)
    check_run(run, root, checkout)
    for name in SUBDIRS:
        sub = run / name
        if not sub.exists():
            _private_mkdir(sub)
        if sub.is_symlink() or not sub.is_dir() or sub.resolve() != sub:
            raise ArtifactError(f"{sub} must be a real directory, not a symlink")
    return run


def _existing_or_new_run(candidate: Path, root: Path) -> Path:
    if not candidate.is_absolute():
        raise ArtifactError(f"ARTIFACT_DIR must be absolute: {candidate}")
    if not candidate.exists() and not candidate.is_symlink():
        if candidate.parent.resolve() != root:
            raise ArtifactError(f"ARTIFACT_DIR must be a directory directly beneath {root}: {candidate}")
        _private_mkdir(candidate)
    run = candidate.resolve()
    if not run.is_dir():
        raise ArtifactError(f"ARTIFACT_DIR is not a directory: {candidate}")
    return run


def check_run(run: Path, root: Path, checkout: Path = CHECKOUT) -> None:
    """Refuse a run directory that is not a direct child of ``root`` or that lies inside the checkout."""
    if run.parent != root:
        raise ArtifactError(f"ARTIFACT_DIR must be a directory directly beneath {root}: {run}")
    if is_within(checkout.resolve(), run):
        raise ArtifactError(f"ARTIFACT_DIR is inside the checkout: {run}")


def check_destination(path: Path, within: Path, checkout: Path = CHECKOUT) -> Path:
    """Return ``path`` resolved, refusing it unless it lies strictly inside ``within`` and outside the checkout.

    A path that does not exist yet is checked through its nearest existing ancestor; callers revalidate after creation.
    """
    if not path.is_absolute() or ".." in path.parts:
        raise ArtifactError(f"path must be absolute without '..': {path}")
    within = within.resolve()
    existing = path
    while not existing.exists() and not existing.is_symlink():
        existing = existing.parent
    resolved = existing.resolve() / path.relative_to(existing)
    if resolved == within or not is_within(within, resolved):
        raise ArtifactError(f"{path} is not inside {within}")
    if is_within(checkout.resolve(), resolved):
        raise ArtifactError(f"{path} is inside the checkout")
    return resolved


def main(argv: list[str]) -> int:
    try:
        if argv[:1] == ["root"] and len(argv) == 1:
            print(ensure_root())
        elif argv[:1] == ["run"] and len(argv) <= 2:
            print(resolve_run(argv[1] if len(argv) == 2 else ""))
        else:
            print(__doc__, file=sys.stderr)
            return 2
    except (ArtifactError, OSError) as error:
        print(f"artifacts: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
