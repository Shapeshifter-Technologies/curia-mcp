"""Tests of the external artifact routing (AGENTS.md, "Artifacts")."""

from __future__ import annotations

import hashlib
import stat
from pathlib import Path

import pytest

from tools.artifacts import (
    SUBDIRS,
    ArtifactError,
    approved_root,
    check_destination,
    ensure_root,
    project_key,
    resolve_run,
)


@pytest.fixture
def checkout(tmp_path: Path) -> Path:
    path = tmp_path / "checkout"
    path.mkdir()
    return path.resolve()


@pytest.fixture
def home(tmp_path: Path) -> Path:
    path = tmp_path / "home"
    path.mkdir()
    return path.resolve()


def mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def test_project_key_is_the_first_12_hex_digits_of_the_checkout_real_path(checkout: Path) -> None:
    expected = hashlib.sha256(str(checkout).encode()).hexdigest()[:12]
    assert project_key(checkout) == f"curia-mcp-{expected}"


def test_a_fresh_run_is_created_private_with_the_standard_subfolders(checkout: Path, home: Path) -> None:
    run = resolve_run("", checkout, home)
    root = approved_root(checkout, home)
    assert run.parent == root and run.name.startswith("run-")
    assert mode(root) == 0o700 and mode(run) == 0o700
    assert sorted(child.name for child in run.iterdir()) == sorted(SUBDIRS)
    assert all(mode(run / name) == 0o700 for name in SUBDIRS)


def test_a_named_run_is_created_once_and_reused(checkout: Path, home: Path) -> None:
    requested = approved_root(checkout, home) / "review-1"
    assert resolve_run(str(requested), checkout, home) == requested
    (requested / "crap" / "kept.txt").write_text("evidence")
    assert resolve_run(str(requested), checkout, home) == requested
    assert (requested / "crap" / "kept.txt").read_text() == "evidence"


@pytest.mark.parametrize("requested", ["relative/run", "/", "ROOT/a/b", "ROOT", "OUTSIDE"])
def test_runs_outside_the_root_relative_or_nested_are_refused(
    checkout: Path, home: Path, tmp_path: Path, requested: str
) -> None:
    root = ensure_root(checkout, home)
    requested = requested.replace("ROOT", str(root)).replace("OUTSIDE", str(tmp_path / "elsewhere"))
    with pytest.raises(ArtifactError):
        resolve_run(requested, checkout, home)


def test_a_run_symlinked_into_the_checkout_is_refused(checkout: Path, home: Path) -> None:
    root = ensure_root(checkout, home)
    (root / "sneaky").symlink_to(checkout)
    with pytest.raises(ArtifactError):
        resolve_run(str(root / "sneaky"), checkout, home)


def test_a_symlinked_root_is_refused(checkout: Path, home: Path, tmp_path: Path) -> None:
    root = approved_root(checkout, home)
    root.parent.mkdir(parents=True)
    (tmp_path / "real").mkdir()
    root.symlink_to(tmp_path / "real")
    with pytest.raises(ArtifactError, match="not a symlink"):
        ensure_root(checkout, home)


def test_a_root_inside_the_checkout_is_refused(checkout: Path) -> None:
    with pytest.raises(ArtifactError, match="inside the checkout"):
        ensure_root(checkout, home=checkout)


def test_destinations_must_stay_inside_their_run_and_outside_the_checkout(checkout: Path, home: Path) -> None:
    run = resolve_run("", checkout, home)
    assert check_destination(run / "crap" / "new" / "deeper", run, checkout) == run / "crap" / "new" / "deeper"
    for bad in (Path("crap/x"), run / ".." / "other", run, run.parent / "other-run"):
        with pytest.raises(ArtifactError):
            check_destination(bad, run, checkout)
    (run / "crap" / "escape").symlink_to(checkout)
    with pytest.raises(ArtifactError):
        check_destination(run / "crap" / "escape" / "x", run, checkout)
