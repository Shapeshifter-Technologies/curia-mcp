"""AH11: the Claude Code marketplace and plugin."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.plugin_support import CLAUDE, ROOT, STATE_OPTION, VERSION, command_line, entries, load, pinned_versions

PINNED_FILES = [
    ROOT / ".claude-plugin" / "marketplace.json",
    CLAUDE / ".claude-plugin" / "plugin.json",
    CLAUDE / ".mcp.json",
    CLAUDE / "hooks" / "hooks.json",
]


def test_claude_marketplace_lists_plugin_curia() -> None:
    marketplace = load(ROOT / ".claude-plugin" / "marketplace.json")
    assert marketplace["name"] == "curia"
    (plugin,) = marketplace["plugins"]
    assert plugin["name"] == "curia"
    assert (ROOT / plugin["source"]).resolve() == CLAUDE
    assert load(CLAUDE / ".claude-plugin" / "plugin.json")["name"] == "curia"


def test_claude_plugin_state_dir_option_defaults_to_curia_mcp() -> None:
    option = load(CLAUDE / ".claude-plugin" / "plugin.json")["userConfig"]["state_dir"]
    assert option["type"] == "directory"
    assert option["default"] == "~/.curia/mcp"
    assert option.get("sensitive") is not True


def test_claude_mcp_server_runs_pinned_uvx_with_state_dir() -> None:
    servers = load(CLAUDE / ".mcp.json")["mcpServers"]
    assert list(servers) == ["curia"]
    server = servers["curia"]
    assert [server["command"], *server["args"]] == ["uvx", f"curia-mcp@{VERSION}", "--state-dir", STATE_OPTION]


@pytest.mark.parametrize("event", ["PreToolUse", "PostToolUse"])
def test_claude_hooks_run_pinned_hook_claude_with_state_dir(event: str) -> None:
    (handler,) = entries(CLAUDE / "hooks" / "hooks.json", event)
    assert handler["type"] == "command"
    # Exec form: Claude Code refuses ${user_config.*} in a shell-form command (V4).
    assert command_line(handler) == ["uvx", f"curia-mcp@{VERSION}", "hook", "claude", "--state-dir", STATE_OPTION]
    assert handler["timeout"] == 60


def test_claude_only_pre_tool_use_blocks_on_hook_failure() -> None:
    (pre,) = entries(CLAUDE / "hooks" / "hooks.json", "PreToolUse")
    (post,) = entries(CLAUDE / "hooks" / "hooks.json", "PostToolUse")
    assert pre["onFailure"] == "block"
    assert "onFailure" not in post


@pytest.mark.parametrize("path", PINNED_FILES, ids=lambda path: str(path.relative_to(ROOT)))
def test_every_pinned_version_equals_the_package_version(path: Path) -> None:
    versions = pinned_versions(path)
    assert versions, f"{path} pins no version"
    assert set(versions) == {VERSION}


def test_version_check_detects_a_mismatch(tmp_path: Path) -> None:
    stale = tmp_path / ".mcp.json"
    stale.write_text((CLAUDE / ".mcp.json").read_text().replace(f"curia-mcp@{VERSION}", "curia-mcp@0.0.9"))
    assert set(pinned_versions(stale)) != {VERSION}
