"""Package metadata: the import package's version is the distribution's (spec §2.2, version 0.1.0)."""

import tomllib
from importlib.metadata import version
from pathlib import Path

import curia_mcp

PYPROJECT = Path(__file__).resolve().parent.parent / "pyproject.toml"


def test_version_matches_pyproject_and_installed_metadata() -> None:
    declared = tomllib.loads(PYPROJECT.read_text())["project"]["version"]
    assert curia_mcp.__version__ == declared == version("curia-mcp")
