---
name: verify-curia-mcp
description: Verify curia-mcp's user-facing behaviour (the `curia-mcp login` link flow, `curia-mcp hook check`, the `curia-mcp hook claude|codex` PreToolUse/PostToolUse hook, approval reuse, execution recording, and the Claude Code and Codex plugins) by driving the real CLI and real agents against a local fake Curia. Use after changing the package, the plugins or the guides, and in Reviewing.
---

# Verify curia-mcp

Drive curia-mcp the way a user does, through its command line and through Claude Code and Codex, against a local fake
Curia that this skill starts. Expected outcomes come from the agent-hooks specification and user stories (the
decision table in spec section 2.3, stories AH3 and AH6 to AH12), not from the code. The feature map is in
`features/` (start with `features/README.md`).

## Scope and contract

- **Covered here:** linking, mapping validation, every decision-table row through the hook command for both agents,
  approval reuse, execution recording, a live Claude Code session and a live Codex CLI session with the hook, and the
  Claude Code plugin install. See `features/README.md` for what each journey proves.
- **Not covered here:** a real Curia server. The live check against Curia's test server (story AH16) is pending and
  needs the user's go-ahead; it is listed as unmapped scope in `features/README.md`. The Codex plugin path (V2) and
  the Codex desktop app need the user's interactive `/hooks` trust review and are not driven by this skill.
- **Full run:** every journey in `features/`. **Targeted run:** the feature files touched by the change, plus
  `hook-decisions.md` whenever `src/curia_mcp/hook.py`, `hookmap.py`, `pending.py` or `governance.py` changed.

## Safety rules (read before running anything)

- Never use `~/.curia`, a real Curia host, or the user's agent configuration. Every state directory is a fresh
  directory under the run's scratch area.
- Never run `uvx curia-mcp@<version>` against the network while the version is unpublished: set the uv variables in
  "Launch" so `uvx` resolves curia-mcp only from the locally built wheel.
- Installing a plugin, `codex exec --dangerously-bypass-hook-trust`, and anything that writes to `~/.claude*` or
  `~/.codex` need the user's explicit authorization for that run. Without it, run only the journeys marked "no agent
  configuration".
- Stop only the processes this run started, by the PID it recorded. Never kill by name.

## Launch

Run from the repository root. `ARTIFACT_DIR` is the approved external run directory
(`python3 tools/artifacts.py root` prints the root; see `AGENTS.md`, "Artifacts").

```bash
make setup                                   # once: .venv from uv.lock
make build                                   # dist/curia_mcp-<version>-py3-none-any.whl
VS="$ARTIFACT_DIR/scratch/verify"; EV="$ARTIFACT_DIR/verification/verify-curia-mcp"
mkdir -p "$VS/wheelhouse" "$EV"; cp dist/*.whl "$VS/wheelhouse/"
export UV_CACHE_DIR="$VS/uv-cache" UV_NO_CONFIG=1
uvx --from "$VS"/wheelhouse/*.whl curia-mcp --help >/dev/null   # online once: fills the scratch cache
export UV_OFFLINE=1 UV_FIND_LINKS="$VS/wheelhouse"             # from now on: curia-mcp only from the local wheel
```

Start the fake Curia with a scenario (the format is in `scripts/fake_curia.py`'s docstring):

```bash
cat > "$VS/scenario.json" <<'JSON'
{"mode": "PROTECT", "verdict": "REVIEW_REQUIRED", "decision_id": "dec-verify-1", "reason": "needs a reviewer",
 "registered": [["deploy_service", "release"]], "approved": []}
JSON
.venv/bin/python skills/verify-curia-mcp/scripts/fake_curia.py --scenario "$VS/scenario.json" \
  --log "$VS/requests.jsonl" --url-file "$VS/url.txt" > "$VS/fake.out" 2>&1 &
echo $! > "$VS/fake.pid"
until [ -s "$VS/url.txt" ]; do sleep 0.2; done; FAKE=$(cat "$VS/url.txt")
```

Ready means `url.txt` holds `http://127.0.0.1:<port>/client`.

## Doctor

Before driving, and after any surprise:

- `kill -0 "$(cat "$VS/fake.pid")"` succeeds and `curl -s "$FAKE/auth/me"` prints `"session_kind": "client"`.
- `uvx curia-mcp@<version> --help` (with the variables above) prints usage listing `login` and `hook`, and
  `UV_OFFLINE=1` is set.
- `unzip -p "$VS"/wheelhouse/*.whl curia_mcp/hook.py | diff - src/curia_mcp/hook.py` is empty (the wheel is the code
  under test); rebuild and refill the wheelhouse otherwise, and delete `$VS/uv-cache` so `uvx` does not reuse an old
  build of the same version.
- `ls ~/.curia/mcp` fails or shows a directory you did not create in this run: the journeys must never touch it.

## Drive

Follow the recipes in `features/`, in this order: `login.md`, `hook-map-check.md`, `hook-decisions.md`,
`approval-and-recording.md`, then (with authorization) `agents-live.md`. Each recipe gives the command, the expected
observable result, and the evidence to keep.

## Evidence

Write every artifact under `$EV` (outside the checkout): each command line, its stdout, stderr and exit status, the
fake's `requests.jsonl` slice for the journey, and agent transcripts. Name files `<feature-id>.<what>`. Never copy a
client session into evidence; the fake's synthetic session is not a secret, but real ones are.

## Cleanup

```bash
kill "$(cat "$VS/fake.pid")"                 # only the fake this run started
rm -rf "$VS"                                 # scratch: state dirs, wheelhouse, uv cache
ls "$EV"                                     # evidence survives
```

If a journey installed a plugin, uninstall it and remove the marketplace as `agents-live.md` says, then compare the
before and after snapshots.

## Helpers

- `scripts/fake_curia.py` (executable; needs the project's `.venv` because it reuses `tests/fake_curia.py`): the fake
  Curia described above. It binds 127.0.0.1 only.
