# curia-mcp

Curia's MCP server and pre-action hooks for Claude Code and Codex.

- **MCP server**: Curia's governance and decision tools (`ask_curia`, `list_governed_actions`, `get_action_context`,
  `check_action`, `list_action_continuations`, `authorize_execution`, `wait_for_action_approval`, `record_execution`,
  `record_outcome`) over stdio, called as your linked Curia install.
- **Hooks**: `curia-mcp hook claude` and `curia-mcp hook codex` let Curia gate the agent tool calls you map to Curia
  business actions, before they run.

## Install and run

The package is published on PyPI as [`curia-mcp`](https://pypi.org/project/curia-mcp/). You need only
[uv](https://docs.astral.sh/uv/getting-started/installation/); uv provides Python 3.11 or later if you have none.

```bash
uvx curia-mcp login --server https://<your-curia-host>/client --state-dir ~/.curia/mcp
uvx curia-mcp --state-dir ~/.curia/mcp          # the MCP server, over stdio
```

Pin a version with `uvx curia-mcp@<version> ...`. If the PyPI release is not available, run the same commands from a
git tag of this repository instead:

```bash
uvx --from git+https://github.com/Shapeshifter-Technologies/curia-mcp@v<version> curia-mcp --help
```

`login` prints a code and a link; approve the code in Curia's console. It stores only the server URL and the client
session in `config.json` in the state directory (`--state-dir`, else `CURIA_MCP_STATE_DIR`, else `~/.curia/mcp`),
readable by you only.

## Canonical copy

This public package is the canonical Curia MCP server and hook. Curia's private repository still carries an older
copy of the bridge; where the two differ, this package wins.

## Development

See `AGENTS.md` for the commands (`make help`). Releases are published from a `v<version>` tag by
`.github/workflows/release.yml` with PyPI trusted publishing.

## Licence

MIT; see `LICENSE`.
