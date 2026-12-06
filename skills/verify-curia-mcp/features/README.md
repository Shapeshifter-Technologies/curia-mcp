# curia-mcp verification map

curia-mcp links a computer to a Curia server, serves Curia's MCP tools, and gates mapped Claude Code and Codex tool
calls through Curia with a PreToolUse/PostToolUse hook. This map lists the user-facing features and how to drive each
one against the local fake Curia of `../scripts/fake_curia.py`.

## Baseline preconditions

- The launch steps of `../SKILL.md` are done: the wheel is built and in `$VS/wheelhouse`, `UV_CACHE_DIR`,
  `UV_NO_CONFIG`, `UV_OFFLINE` and `UV_FIND_LINKS` are exported, the fake runs and `$FAKE` holds its URL.
- `VERSION` is `pyproject.toml`'s version (`0.1.0` today); `$EV` is the evidence directory.
- Every state directory is new and under `$VS`. Nothing reads or writes `~/.curia`.

## Driving conventions

- Commands are literal; run them from the repository root unless a recipe says otherwise.
- Hook events are the JSON files in `tests/fixtures/<agent>/` (recorded agent inputs with a neutral `cwd`). Pipe them
  into `uvx curia-mcp@$VERSION hook <agent> --state-dir <dir>`.
- Change Curia's answer by rewriting `$VS/scenario.json`; the fake re-reads it on every request.
- A hook answer of "no output" means empty stdout and exit status 0.

## Proof and skip reporting

- Keep, per step: the command, stdout, stderr, exit status, and the new lines of `$VS/requests.jsonl`.
- A deny is proven by the JSON on stdout and, in a live agent, by the agent reporting the block and the command not
  running. A pass is proven by empty stdout and, live, by the command's output.
- A journey whose precondition is missing (for example no authorization to install a plugin) is reported as blocked
  with that precondition, never as passed through another path.

## Feature entry contract

Each feature file has an H1 and a one-paragraph description, then exactly four H2 sections: `Sub-features`,
`How to get to it (user POV)`, `Driving it with <harness>` (starting with `Preconditions:`), and `Gotchas`.

## Features

- [Link to Curia](./login.md): `curia-mcp login` and the `/auth/me` check (AH3).
- [Check the mapping file](./hook-map-check.md): `curia-mcp hook check` (AH6).
- [Hook decisions](./hook-decisions.md): every row of the decision table for both agents (AH7, AH8).
- [Approval and recording](./approval-and-recording.md): approval reuse and execution recording (AH9, AH10).
- [Live agents and plugins](./agents-live.md): a real Claude Code and Codex CLI session, and the Claude Code plugin
  install (AH8 V1, AH11, AH12).

## Unmapped scope

- The MCP server's nine tools (AH4) are covered by the automated tests (`tests/test_server.py`), not by a recipe here.
- The live check against Curia's test server, `https://curia-test.arrowmarkets.net/client` (AH16): pending. It needs
  the user's go-ahead, a linked state directory and the server change deployed.
- The Codex plugin through `codex plugin add` (V2) and the Codex desktop app: pending the user's interactive `/hooks`
  trust review.
- The guides' commands that need a published package, a real Curia, or changes to the user's agent configuration
  (`codex mcp add`/`remove`, editing `~/.codex/hooks.json`) (AH13, AH14): checked in AH16. The guides' `hook check`
  and `/auth/me` commands are the `check-example` and `login-check` steps here.
