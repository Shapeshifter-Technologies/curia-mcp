"""Shared helpers for the plugin tests (AH11, AH12)."""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
CLAUDE = ROOT / "plugins" / "claude-code"
CODEX = ROOT / "plugins" / "codex"
STATE_OPTION = "${user_config.state_dir}"


def load(path: Path) -> dict:
    return json.loads(path.read_text())


def entries(hooks_file: Path, event: str) -> list[dict]:
    groups = load(hooks_file)["hooks"][event]
    assert [group["matcher"] for group in groups] == ["*"]  # every tool
    return groups[0]["hooks"]


def command_line(handler: dict) -> list[str]:
    """A hook handler's command as an argument list (exec form, or shell form split on spaces)."""
    return [handler["command"], *handler["args"]] if "args" in handler else handler["command"].split()


def pinned_versions(path: Path) -> list[str]:
    text = path.read_text()
    found = re.findall(r"curia-mcp@([^\s\"']+)", text)
    if path.name in ("plugin.json", "marketplace.json"):
        found += [str(value) for value in re.findall(r'"version":\s*"([^"]+)"', text)]
    return found
