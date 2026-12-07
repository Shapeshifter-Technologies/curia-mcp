"""The ``curia-mcp`` command.

curia-mcp login --server https://<your-curia-host>/client [--state-dir DIR]
curia-mcp hook claude|codex [--state-dir DIR]   answer one agent hook event (JSON on stdin)
curia-mcp hook check [--state-dir DIR]          validate hook-map.toml
curia-mcp [--state-dir DIR]                     serve Curia's MCP tools over stdio
"""

from __future__ import annotations

import argparse
import sys

from .client import LOGIN

EPILOG = f"""commands:
  {LOGIN} --server URL [--state-dir DIR] link this install to your Curia user
  curia-mcp hook claude|codex [--state-dir DIR]  the PreToolUse/PostToolUse hook (event JSON on stdin)
  curia-mcp hook check [--state-dir DIR]         validate hook-map.toml
  curia-mcp [--state-dir DIR]                    serve Curia's MCP tools over stdio (the default)
"""


def _serve(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(
        prog="curia-mcp",
        description="Curia's MCP server (stdio). Link first: curia-mcp login",
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--state-dir", help="where login stored config.json (default CURIA_MCP_STATE_DIR or ~/.curia/mcp)")
    args = ap.parse_args(argv)
    from .client import state_dir
    from .server import serve  # the only import of the MCP SDK

    serve(state_dir(args.state_dir))
    return 0


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] == ["login"]:
        from .login import login

        return login(args[1:])
    if args[:1] == ["hook"]:
        from .hook import main as hook_main

        return hook_main(args[1:])
    return _serve(args)


if __name__ == "__main__":
    sys.exit(main())
