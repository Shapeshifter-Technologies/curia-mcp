# Approval and recording

After a reviewer approves a decision in Curia, retrying the same call runs it under that approval without a new
review. When a gated call that Curia let through has run, the PostToolUse hook records it in Curia as executed, with
only the tool's name and the call's ID; denied calls are never recorded and outcomes are never sent.

## Sub-features

- `approve-retry` the same call after approval: no output, no new evaluation, the approved ID remembered.
- `approve-other-params` a call with other parameters: evaluated afresh.
- `record-executed` PostToolUse after an allowed call posts `/decision/execution` with status `EXECUTED` once.
- `record-denied` PostToolUse after a denied call sends nothing.
- `record-no-outcome` no run ever sends `/decision/outcome`.

## How to get to it (user POV)

- Retry the denied call in Claude Code or Codex after approving it in the Curia console.
- Indirectly: every tool call that runs with the hooks installed.

## Driving it with the shell and the fake Curia

Preconditions:

- The preconditions of `hook-decisions.md`; scenario `PROTECT` / `REVIEW_REQUIRED` / `dec-verify-1`; no
  `$VS/state-hook/hook-pending.json`.

- **Denied first.** Run `hook claude pre-bash-mapped` then `hook claude post-bash-mapped`. The first denies with
  `dec-verify-1`; the second prints only `exit=0`; `requests.jsonl` has no `/decision/execution` line.
- **Approve.** Add to the scenario
  `"approved": [{"decision_id": "dec-verify-1", "action": "deploy_service", "target": "prod", "purpose": "release", "parameters": {"command": "kubectl apply -f deploy.yaml -n prod"}}]`.
- **Retry.** Run `hook claude pre-bash-mapped`. Output is only `exit=0`; `requests.jsonl` shows
  `GET /decision/continuations` and `POST /decision/authorize` for `dec-verify-1` and no new
  `POST /decision/evaluate`. `$VS/state-hook/hook-pending.json` (mode 600) maps `toolu_02` to `dec-verify-1`.
- **Record.** Run `hook claude post-bash-mapped`. Output is only `exit=0`; `requests.jsonl` gains one
  `POST /decision/execution` with body
  `{"decision_record_id": "dec-verify-1", "status": "EXECUTED", "details": {"tool_name": "Bash", "tool_use_id": "toolu_02"}}`;
  `hook-pending.json` no longer holds `toolu_02`. Running the PostToolUse again sends nothing.
- **Other parameters.** Run the Codex fixture `hook codex pre-bash-mapped` with its command changed (copy the file
  and edit `tool_input.command` to `kubectl apply -f other.yaml -n prod`). It is evaluated afresh and denied with
  `dec-verify-1` from the scenario's evaluation.
- **No outcome.** `grep -c '"/decision/outcome"' "$VS/requests.jsonl"` prints `0`.

## Gotchas

- Approval reuse compares parameters exactly; any change in the mapped parameters is a new call.
- The fake's approved list stays approved forever; a real Curia marks a decision executed after recording.
