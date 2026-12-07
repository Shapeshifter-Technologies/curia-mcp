"""AH12: the Codex marketplace and plugin, and the manual ~/.codex/hooks.json example."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.plugin_support import CODEX, ROOT, VERSION, command_line, entries, load, pinned_versions

PINNED_FILES = [
    CODEX / ".codex-plugin" / "plugin.json",
    CODEX / ".mcp.json",
    CODEX / "hooks" / "hooks.json",
    ROOT / "examples" / "codex-hooks.json",
]


def test_codex_marketplace_lists_plugin_curia() -> None:
    marketplace = load(ROOT / ".agents" / "plugins" / "marketplace.json")
    assert marketplace["name"] == "curia"
    (plugin,) = marketplace["plugins"]
    assert plugin["name"] == "curia"
    assert plugin["source"]["source"] == "local"
    assert (ROOT / plugin["source"]["path"]).resolve() == CODEX


def test_codex_plugin_manifest_points_at_its_mcp_and_hooks_files() -> None:
    manifest = load(CODEX / ".codex-plugin" / "plugin.json")
    assert manifest["name"] == "curia"
    assert (CODEX / manifest["mcpServers"]).resolve() == CODEX / ".mcp.json"
    assert (CODEX / manifest["hooks"]).resolve() == CODEX / "hooks" / "hooks.json"


def test_codex_mcp_server_runs_pinned_uvx() -> None:
    servers = load(CODEX / ".mcp.json")["mcpServers"]
    assert list(servers) == ["curia"]
    # No userConfig equivalent in Codex (V4): the default state directory or CURIA_MCP_STATE_DIR applies.
    assert [servers["curia"]["command"], *servers["curia"]["args"]] == ["uvx", f"curia-mcp@{VERSION}"]


@pytest.mark.parametrize("hooks_file", [CODEX / "hooks" / "hooks.json", ROOT / "examples" / "codex-hooks.json"])
@pytest.mark.parametrize("event", ["PreToolUse", "PostToolUse"])
def test_codex_hooks_run_pinned_hook_codex(hooks_file: Path, event: str) -> None:
    (handler,) = entries(hooks_file, event)
    assert handler["type"] == "command"
    assert command_line(handler) == ["uvx", f"curia-mcp@{VERSION}", "hook", "codex"]
    assert handler["timeout"] == 60


@pytest.mark.parametrize("path", PINNED_FILES, ids=lambda path: str(path.relative_to(ROOT)))
def test_every_pinned_version_equals_the_package_version(path: Path) -> None:
    versions = pinned_versions(path)
    assert versions, f"{path} pins no version"
    assert set(versions) == {VERSION}
