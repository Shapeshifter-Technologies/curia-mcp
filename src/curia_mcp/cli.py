"""The ``curia-mcp`` command.

curia-mcp login --server https://<your-curia-host>/client [--state-dir DIR]
curia-mcp [--state-dir DIR]                     serve Curia's MCP tools over stdio
"""

from __future__ import annotations

import argparse
import sys

from .client import LOGIN

EPILOG = f"""commands:
  {LOGIN} --server URL [--state-dir DIR]   link this install to your Curia user
  curia-mcp [--state-dir DIR]                  serve Curia's MCP tools over stdio (the default)
"""


def _serve(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(
        prog="curia-mcp",
        description="Curia's MCP server (stdio). Link first: curia-mcp login",
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--state-dir", help="where login stored config.json (default CURIA_MCP_STATE_DIR or ~/.curia/mcp)")
    ap.parse_args(argv)
    raise SystemExit("the MCP server is not available yet")


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] == ["login"]:
        from .login import login

        return login(args[1:])
    return _serve(args)


if __name__ == "__main__":
    sys.exit(main())
