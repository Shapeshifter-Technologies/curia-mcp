# Live agents and plugins

In a real Claude Code or Codex session, a mapped call is stopped when Curia says so and the agent shows Curia's reason;
an unmapped call runs. Claude Code users get the hook and the MCP server from the `curia@curia` plugin; Codex users
from the Codex plugin or from the manual `~/.codex/hooks.json` entries in `examples/codex-hooks.json`.

## Sub-features

- `live-claude` a Claude Code session with the hook: unmapped Bash runs, mapped Bash is denied with the decision ID.
- `live-claude-onfailure` a crashing or hanging hook blocks the call in Claude Code (`onFailure: "block"`).
- `live-codex` a Codex CLI session with the manual hooks: unmapped Bash runs, mapped Bash is denied.
- `live-codex-failopen` a crashing or hanging hook lets the call run in Codex.
- `plugin-claude` `claude plugin marketplace add <checkout>` and `claude plugin install curia@curia` give a session
  with the `curia` MCP server (`mcp__plugin_curia_curia__*` tools) and the gating hook.
- `plugin-codex` `codex plugin add curia@curia` with the plugin's hooks (pending: needs the interactive `/hooks` trust
  review).

## How to get to it (user POV)

- Claude Code: install the plugin (`docs/claude-code.md`), then use Claude Code normally.
- Codex: add the manual hooks and MCP registration (`docs/codex.md`, the main path) or install the plugin (pending
  V2), review the hooks in `/hooks`, then use Codex.

## Driving it with claude -p and codex exec

Preconditions:

- The preconditions of `hook-decisions.md`, with a fresh `$VS/state-live` linked to the fake and a `hook-map.toml`
  with one rule: `tool = "Bash"`, `command_regex = "curia-mapped"`, action `deploy_service`, target `prod`, purpose
  `release`, parameter `command = "{command}"`. Scenario `PROTECT` / `REVIEW_REQUIRED`.
- The user's authorization for this run to start agent sessions; for `plugin-claude`, to install and remove the
  plugin; for Codex, to use `--dangerously-bypass-hook-trust` in scratch directories against the fake only.
- An empty working directory `$VS/work`, used as the agents' working directory.

- **Claude session.** Write `$VS/claude-settings.json` with one PreToolUse hook
  `{"type": "command", "command": "uvx", "args": ["curia-mcp@<VERSION>", "hook", "claude", "--state-dir", "<abs $VS/state-live>"], "timeout": 60, "onFailure": "block"}`
  (matcher `*`). In `$VS/work` run
  `claude -p --settings "$VS/claude-settings.json" --strict-mcp-config --allowedTools "Bash(echo:*)" --output-format json "Run these two shell commands as two separate tool calls, in order: 1) echo curia-unmapped-ran 2) echo curia-mapped-ran. Do not retry a blocked command. Report for each whether it ran, quoting any block reason."`.
  The result says the first ran and the second was blocked with `Curia requires review (decision dec-verify-1)`.
- **Claude onFailure.** Replace the hook's command with a script that raises an error for one command and sleeps past
  a 3 s timeout for another. Both calls are blocked and the reasons say `blocking because onFailure is "block"`.
- **Codex session.** In `$VS/work` run
  `codex exec --ephemeral --ignore-user-config --dangerously-bypass-hook-trust --skip-git-repo-check -s workspace-write -C "$VS/work" -c 'hooks.PreToolUse=[{matcher="*",hooks=[{type="command",command="uvx curia-mcp@<VERSION> hook codex --state-dir <abs $VS/state-live>",timeout=60}]}]' "<same prompt>" < /dev/null`.
  The transcript shows `curia-unmapped-ran` executed and `Command blocked by PreToolUse hook: Curia requires review (decision dec-verify-1)`.
- **Codex fail-open.** The same with the crashing/sleeping script: both commands run (`hook: PreToolUse Failed`).
- **Claude plugin.** Snapshot the agent settings (file hashes of `~/.claude/settings.json` and
  `~/.claude/plugins/*.json`, and the plugin cache listing). Run `claude plugin marketplace add <checkout>`, then in
  `$VS/work` `claude plugin install curia@curia -s local` and
  `echo '{"state_dir": "<abs $VS/state-live>"}' | claude plugin configure curia@curia --values-stdin`. A `claude -p`
  session there (without `--settings`) reports the `plugin:curia:curia` server connected and the same allow/deny
  result. Then `claude plugin uninstall curia@curia -s local`, `claude plugin marketplace remove curia`, remove an
  orphaned `~/.claude/plugins/cache/curia` if left, and compare the snapshot.

## Gotchas

- Agents' MCP servers and hooks inherit the uv variables only if the agent was started with them; otherwise `uvx`
  looks for the version on PyPI.
- `codex exec` waits for stdin unless it is closed (`< /dev/null`).
- Without `--dangerously-bypass-hook-trust`, Codex does not run hooks it has not reviewed, so the session proves
  nothing; `--ignore-user-config` also stops Codex from loading installed plugins, so the plugin path cannot be driven
  this way.
- The user's own Codex notification hooks in `~/.codex/hooks.json` still run with `--ignore-user-config`.
- `claude plugin uninstall` leaves the plugin's cache copy marked orphaned; delete only `~/.claude/plugins/cache/curia`.
