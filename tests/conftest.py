"""Shared fixtures: a fake Curia per test and a state directory linked to it."""

from __future__ import annotations

import secrets
from collections.abc import Iterator
from pathlib import Path

import pytest

from curia_mcp.client import write_config
from tests.fake_curia import FakeCuria


def sentinel(kind: str) -> str:
    """A value searched for byte for byte (user stories: "Sentinel")."""
    return f"SENTINEL-{kind}-{secrets.token_hex(8)}"


@pytest.fixture
def fake() -> Iterator[FakeCuria]:
    server = FakeCuria().start()
    yield server
    server.stop()


@pytest.fixture
def token() -> str:
    return sentinel("token")


@pytest.fixture
def state(tmp_path: Path, fake: FakeCuria, token: str) -> Path:
    """A state directory linked to the fake Curia with a sentinel client session."""
    directory = tmp_path / "state"
    write_config(directory, fake.url, token)
    return directory


@pytest.fixture(autouse=True)
def _no_ambient_state_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """No test reads the user's ~/.curia or an inherited CURIA_MCP_STATE_DIR."""
    monkeypatch.delenv("CURIA_MCP_STATE_DIR", raising=False)
    monkeypatch.delenv("CURIA_MCP_SERVER_URL", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
