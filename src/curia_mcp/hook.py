"""``curia-mcp hook claude|codex|check``: Curia's pre-action hooks. Standard library only (spec D22)."""

from __future__ import annotations

import argparse

from . import hookmap
from .client import state_dir


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="curia-mcp hook", description="Curia's pre-action hooks")
    ap.add_argument("command", choices=("check",), help="check: validate hook-map.toml")
    ap.add_argument("--state-dir", help="the state directory (default CURIA_MCP_STATE_DIR or ~/.curia/mcp)")
    return ap


def main(argv: list[str]) -> int:
    args = _parser().parse_args(argv)
    status, lines = hookmap.check(state_dir(args.state_dir))
    for line in lines:
        print(line)
    return status
