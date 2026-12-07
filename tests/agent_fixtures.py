"""Hook input fixtures for ``curia-mcp hook claude|codex``: one PreToolUse and one PostToolUse document per call kind.

Their shapes were recorded from the installed agents (Claude Code 2.1.337, codex-cli 0.174.0) on 2026-12-06 and
rewritten with neutral paths and IDs. Codex names its shell tool ``Bash`` (command in ``tool_input.command``), its
patch tool ``apply_patch`` (the patch text in ``tool_input.command``, relative paths on ``*** Add File:``,
``*** Update File:``, ``*** Delete File:`` and ``*** Move to:`` lines) and MCP tools ``mcp__<server>__<tool>``; both
agents send a per-call ``tool_use_id`` and run PostToolUse for all three kinds.
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent / "fixtures"
AGENTS = ("claude", "codex")
KINDS = ("bash-unmapped", "bash-mapped", "edit-mapped", "curia-mcp", "other-mcp")


def fixture(agent: str, event: str, kind: str) -> dict:
    """``event`` is ``pre`` or ``post``."""
    return json.loads((ROOT / agent / f"{event}-{kind}.json").read_text())
