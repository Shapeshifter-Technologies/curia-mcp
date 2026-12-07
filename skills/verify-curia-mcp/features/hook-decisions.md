# Hook decisions

Before an agent runs a tool call, `curia-mcp hook claude` or `curia-mcp hook codex` decides it: unmapped calls and
Curia's own tools pass silently; a mapped call is checked with Curia and is denied, passed, or (Claude Code in
Recommend mode) passed with a context line, following the decision table of the specification (section 2.3). The hook
never answers "allow" or "ask".

## Sub-features

- `decide-unmapped` an unmapped call and Curia's own MCP tools: no output, no request to Curia.
- `decide-review` Protect `REVIEW_REQUIRED`: deny naming the decision ID, the console and `wait_for_action_approval`.
- `decide-block` Protect `BLOCK` and `MISSING_INFORMATION`: deny with Curia's reason and the decision ID.
- `decide-allow` Protect `ALLOW`: no output.
- `decide-shadow` Shadow (any verdict): no output, nothing on stderr.
- `decide-recommend` Recommend: Claude Code gets `additionalContext` `Curia (Recommend): <verdict> for decision <id>: <reason>`;
  Codex gets no output.
- `decide-mapping` an unregistered action or purpose: deny `MAPPING_REQUIRED`, no evaluation.
- `decide-unavailable` Curia unreachable or not linked: deny naming the cause.
- `decide-invalid-map` an invalid `hook-map.toml`: every call but Curia's own tools denied, naming the file.

## How to get to it (user POV)

- Indirectly: every tool call in Claude Code or Codex with the plugin or the manual hooks installed.
- Directly: `uvx curia-mcp hook claude|codex --state-dir <dir>` with the agent's hook JSON on stdin.

## Driving it with the shell and the fake Curia

Preconditions:

- The baseline of `README.md`; `$VS/state-hook` linked to the fake (run the `login-link` step of `login.md` with
  `--state-dir "$VS/state-hook"`), and `examples/hook-map.toml` copied into it.
- The scenario registers only `deploy_service` with purpose `release`.
- Define `hook() { uvx curia-mcp@$VERSION hook "$1" --state-dir "$VS/state-hook" < "tests/fixtures/$1/$2.json"; echo "exit=$?"; }`.

- **Unmapped.** For both agents run `hook <agent> pre-bash-unmapped` and `hook <agent> pre-curia-mcp` (and
  `hook claude pre-curia-plugin-mcp`). Output is only `exit=0`; `requests.jsonl` gains no line.
- **Review.** With the scenario's verdict `REVIEW_REQUIRED` and mode `PROTECT`, run `hook claude pre-bash-mapped` and
  `hook codex pre-bash-mapped`. Each prints one JSON object
  `{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": "Curia requires review (decision dec-verify-1). ..."}}`
  and `exit=0`. `requests.jsonl` shows `GET /decision/continuations` (query `limit=100`), `GET /auth/me`,
  `/governance`, `/authority`, `/agent-registry`, then `POST /decision/evaluate` with body exactly `action`,
  `target`, `purpose` and `parameters` (`{"command": "kubectl apply -f deploy.yaml -n prod"}`) and no `actor`.
- **Block.** Set the verdict to `BLOCK` (then `MISSING_INFORMATION`) and repeat. The reason starts
  `Curia: BLOCK (decision dec-verify-1): ` followed by the scenario's reason.
- **Allow.** Set the verdict to `ALLOW`. Output is only `exit=0`.
- **Shadow.** Set the mode to `SHADOW` and the verdict to `BLOCK`. Output is only `exit=0`; stderr is empty.
- **Recommend.** Set the mode to `RECOMMEND` and the verdict to `BLOCK`. `hook claude pre-bash-mapped` prints
  `{"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": "Curia (Recommend): BLOCK for decision dec-verify-1: <reason>"}}`;
  `hook codex pre-bash-mapped` prints only `exit=0`.
- **Mapping required.** Back to `PROTECT`, run `hook codex pre-edit-mapped` (the pricing rule's action is not
  registered). The deny reason contains `MAPPING_REQUIRED` and `"change_pricing"`; `requests.jsonl` shows no
  `POST /decision/evaluate` for it.
- **Unreachable.** Point a copy of the state directory at a closed port (edit `server` in its `config.json` to
  `http://127.0.0.1:9/client`) and run `hook claude pre-bash-mapped` against the copy. The deny reason contains
  `Curia is unreachable`; `hook claude pre-bash-unmapped` still prints only `exit=0`.
- **Invalid map.** Write `version = 3` into another copy's `hook-map.toml`. Every fixture except `pre-curia-mcp`
  is denied with the file's path and `version must be 1`; no request is made.

## Gotchas

- The fixtures' `tool_use_id`s are fixed: after an `ALLOW`, Shadow or Recommend run, `hook-pending.json` holds an
  entry for that ID until a PostToolUse for it runs; delete the file between unrelated steps.
- `uvx` needs `UV_OFFLINE=1` and `UV_FIND_LINKS` set in the same shell, or it looks for curia-mcp on PyPI.
- A deny is still exit 0: judge by stdout, not by the exit status.
