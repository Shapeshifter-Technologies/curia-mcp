# Link to Curia

A user links this computer to a Curia server once per state directory with `curia-mcp login`: the command shows a
code and the console's `/link` page, waits until the code is approved there, stores the link in
`<state-dir>/config.json` (mode 0600) and says who the install is linked as. The link can be checked later against
Curia's `/auth/me`.

## Sub-features

- `login-link` links a new state directory and prints the user, account and install name.
- `login-file` stores exactly the server and the client session, readable only by the user.
- `login-check` the guide's `/auth/me` check prints the user, account and `session_kind: client`.
- `login-missing` a hook or tool run without a link says to run `curia-mcp login`.

## How to get to it (user POV)

- `uvx curia-mcp login --server https://<your-curia-host>/client --state-dir ~/.curia/<name>` in a terminal.
- The `/auth/me` check from the guides (`docs/claude-code.md`, "Link and verify").

## Driving it with the shell and the fake Curia

Preconditions:

- The baseline of `README.md`; the fake's link flow approves at once.
- `$VS/state-login` does not exist.

- **Link.** Run `uvx curia-mcp@$VERSION login --server "$FAKE" --state-dir "$VS/state-login"`. Exit status 0; stdout
  shows the code `VRFY-0001`, a `/link` URL, `linked as verify-user (Verify Account)` and the stored file's path; the
  synthetic session `verify-client-session-not-a-secret` appears in neither stdout nor stderr.
- **File.** Run `stat -f '%Lp' "$VS/state-login/config.json"` (macOS; `stat -c '%a'` on Linux) and
  `python3 -c 'import json,sys; print(sorted(json.load(open(sys.argv[1]))))' "$VS/state-login/config.json"`. They
  print `600` and `['client_session', 'server']`.
- **Check.** Run `uvx --from curia-mcp==$VERSION python -c 'from curia_mcp.client import ServerClient, state_dir; me = ServerClient.from_config(state_dir("'"$VS/state-login"'")).call("GET", "/auth/me"); print(me.get("name"), me.get("account_name"), "session_kind:", me.get("session_kind"))'`.
  It prints `verify-user Verify Account session_kind: client`.
- **Missing link.** Run `uvx curia-mcp@$VERSION hook claude --state-dir "$VS/state-none" < tests/fixtures/claude/pre-bash-mapped.json`
  after copying `examples/hook-map.toml` into a new `$VS/state-none`. Stdout is a deny whose reason contains
  `not linked` and `curia-mcp login`; `requests.jsonl` gains no line.

## Gotchas

- `requests.jsonl` shows `/link/start` with `client_kind` `mcp`; headers are not logged, so the session never lands
  there.
- Running `login` against a real host opens a real link request: never do that in this skill.
