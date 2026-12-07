# Curia for Codex

This guide sets up Curia for Codex: Curia's MCP server and a hook that asks Curia before Codex runs a tool call you
have mapped to a Curia business action. It covers the Codex CLI and the Codex desktop app, install, linking, mapping,
what each verdict does, approval, uninstall and troubleshooting, and where Codex behaves differently from Claude Code.

The examples use a generic host, `https://<your-curia-host>/client`. The worked example is Curia's test server,
`https://curia-test.arrowmarkets.net/client`, with the state directory `~/.curia/mcp-shaper-test`.

> **Status of the plugin path.** The main path in this guide is the manual setup: entries in `~/.codex/hooks.json` and
> a `codex mcp add` registration. Installing the `curia@curia` plugin also works, but whether Codex runs a plugin's
> hooks after the `/hooks` trust review is still being checked for the CLI and the desktop app (pending V2). Until
> then, use the manual setup.

## What the hook does and does not do

Curia adds two things to Codex:

- **Curia's MCP server** (`curia`), with nine tools:

  | Tool | What it does |
  |------|--------------|
  | `ask_curia` | Asks Curia about evidence from the sources connected and synced in Curia. |
  | `list_governed_actions` | Lists the registered business actions with their purposes and parameter names. |
  | `get_action_context` | Gets the policy, delegated limits and past outcomes that apply before proposing an action. |
  | `check_action` | Asks Curia to observe (Shadow), advise (Recommend) or gate (Protect) a business action. |
  | `list_action_continuations` | Finds your unfinished Curia actions, for example after an approval wait timed out. |
  | `authorize_execution` | Checks a decision immediately before executing it. |
  | `wait_for_action_approval` | Waits up to two minutes for a reviewer to approve a decision. |
  | `record_execution` | Records whether and how an approved action was executed. |
  | `record_outcome` | Records the observed business outcome of a decision. |

- **A hook** (`curia-mcp hook codex`) that runs before and after every tool call.

Before a tool call, the hook looks the call up in your mapping file, `hook-map.toml`. If a rule matches, the hook
asks Curia about the business action the rule names, and Curia's answer can stop the call. After a gated call has
run, the hook records it in Curia as executed.

What it does not do:

- It does not gate calls you have not mapped. An unmapped call runs as usual, with no Curia check and no Curia
  record.
- It never approves a call on its own. When Curia allows a call, the hook says nothing and Codex's normal approval
  settings still apply.
- It never gates Curia's own MCP tools.
- It sends Curia only the business action, target, purpose and the parameters your rule names. It does not send a
  call's full input or output.
- It does not record outcomes. Record the business result of a call yourself with the `record_outcome` tool.
- It cannot stop a call when the hook itself fails: Codex runs a call whose hook crashed or timed out.

## Prerequisites

[uv](https://docs.astral.sh/uv/getting-started/installation/) is the only requirement. Curia runs through `uvx`,
which downloads the pinned `curia-mcp` package and, if needed, a suitable Python.

You also need an account on a Curia server, where you can approve the link in its console. Hooks are on by default in
Codex; `[features] hooks = false` in `~/.codex/config.toml` turns all of them off, Curia's included.

## Install

First link this computer to your Curia server. Each Curia server gets its own state directory:

```bash
uvx curia-mcp login --server https://<your-curia-host>/client --state-dir ~/.curia/<name>
```

For Curia's test server:

```bash
uvx curia-mcp login --server https://curia-test.arrowmarkets.net/client --state-dir ~/.curia/mcp-shaper-test
```

### Manual setup (main path)

Register Curia's MCP server with Codex, using the same state directory:

```bash
codex mcp add curia -- uvx curia-mcp@0.1.0 --state-dir ~/.curia/mcp-shaper-test
```

Add the hook to `~/.codex/hooks.json`. If the file already has hooks, add these two entries to its `PreToolUse` and
`PostToolUse` lists instead of replacing it:

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "*",
        "hooks": [
          {
            "type": "command",
            "command": "uvx curia-mcp@0.1.0 hook codex",
            "timeout": 60
          }
        ]
      }
    ],
    "PostToolUse": [
      {
        "matcher": "*",
        "hooks": [
          {
            "type": "command",
            "command": "uvx curia-mcp@0.1.0 hook codex",
            "timeout": 60
          }
        ]
      }
    ]
  }
}
```

As written, the hook uses the state directory `~/.curia/mcp`. For another state directory, such as the worked
example's, append `--state-dir /Users/<you>/.curia/mcp-shaper-test` (the full path) to both commands.

Then start Codex, open `/hooks` and review and trust the two Curia hooks. Codex does not run hooks you have not
trusted. The desktop app has the same review; its steps are checked in the live check (pending).

### Plugin (pending V2)

```bash
codex plugin marketplace add Shapeshifter-Technologies/curia-mcp
codex plugin add curia@curia
```

Then review and trust the plugin's hooks in `/hooks`. The plugin has no setting for the state directory: it uses
`~/.curia/mcp`, or `CURIA_MCP_STATE_DIR` if it is set in the environment Codex starts from. Use either the plugin or
the manual setup, not both.

## Link and verify

`curia-mcp login` prints a short code and a link to your Curia console's `/link` page. Open the page, sign in, check
that the code matches and approve it. The command waits while you do this, then stores the link in
`<state-dir>/config.json` (readable only by you) and prints who you are linked as:

```text
[curia-mcp] linked as <your name> (<your account>): install "<install name>"
[curia-mcp] client session stored in /Users/<you>/.curia/mcp-shaper-test/config.json
```

To check the link at any time, ask Curia who you are:

```bash
uvx --from curia-mcp==0.1.0 python -c 'from curia_mcp.client import ServerClient, state_dir; me = ServerClient.from_config(state_dir("~/.curia/mcp-shaper-test")).call("GET", "/auth/me"); print(me.get("name"), me.get("account_name"), "session_kind:", me.get("session_kind"))'
```

It prints your user, your account and `session_kind: client`. `codex mcp list` shows the `curia` registration.

## The mapping file

Curia's registry knows business actions, such as `deploy_service`, not agent tools, such as `Bash` or `apply_patch`.
The mapping file says which tool calls are which business action. In a future version this mapping may move into
Curia itself.

The file is `hook-map.toml` in the state directory the hook uses, for example
`~/.curia/mcp-shaper-test/hook-map.toml`. Without it, every call is unmapped. Rules are checked in order and the first
matching rule wins.

Run this after every edit:

```bash
uvx curia-mcp hook check --state-dir ~/.curia/mcp-shaper-test
```

It prints `hook-map.toml OK: <n> rules`, or each error with its rule. An invalid file makes the hook deny every tool
call except Curia's own tools, so check before you go back to work.

In Codex, shell commands are the tool `Bash` (with the command in `command`), file edits are `apply_patch` (the rule's
`path_glob` is matched against the paths the patch names), and other MCP servers' tools are
`mcp__<server>__<tool>`. The example in `examples/hook-map.toml` has one rule of each kind:

```toml
# Example ~/.curia/<state-dir>/hook-map.toml for curia-mcp's hooks (Claude Code and Codex).
#
# Curia's registry knows business actions (for example deploy_service), not agent tools (Bash, Edit, apply_patch).
# This file says which tool calls are which business action. A call that matches no rule is unmapped: it runs with
# no Curia check and no Curia record. The first matching rule wins. Run `curia-mcp hook check` after every edit: an
# invalid file makes the hook deny every tool call except Curia's own tools.

version = 1

# Shell calls: both Claude Code and Codex name their shell tool "Bash" and pass the command in tool_input.command.
[[rule]]
name = "production deploys"
tool = "Bash"
command_regex = "^kubectl apply .* -n prod\\b"   # searched in the command
action = "deploy_service"                         # a registered Curia action
target = "prod"
purpose = "release"
[rule.parameters]
command = "{command}"                             # {field} is replaced by tool_input's field

# File edits: Claude Code's Edit and Write (tool_input.file_path) and Codex's apply_patch (the paths the patch names).
[[rule]]
name = "pricing config edits"
tool_regex = "^(Edit|Write|MultiEdit|apply_patch)$"
path_glob = "config/pricing/*"                    # fnmatch; * also matches /; relative to the session's directory
action = "change_pricing"
target = "pricing-config"
purpose = "pricing_update"

# Another MCP server's tools: Claude Code and Codex both name them mcp__<server>__<tool>.
[[rule]]
name = "ad budget changes"
tool_regex = "^mcp__ads__set_budget$"
action = "reallocate_media_budget"
target = "{campaign}"
purpose = "campaign_performance_optimization"
[rule.parameters]
amount = "{amount}"
```

Each action and purpose must be registered in Curia for your account; `list_governed_actions` shows them.

## Verdicts

What happens to a call, by situation:

| Situation | Codex |
|-----------|-------|
| Unmapped call, or Curia's own MCP tool | no output, exit 0 |
| Shadow (any verdict) | no output |
| Protect, `ALLOW` | no output |
| Protect, `REVIEW_REQUIRED` | `permissionDecision: "deny"`, same reason |
| Protect, `BLOCK` or `MISSING_INFORMATION` | deny, Curia's reason |
| Approval reuse finds `REEVALUATE_REQUIRED` | same |
| `MAPPING_REQUIRED` (local or server) | same |
| Curia unreachable, not linked or signed out, or a 5xx, on a mapped call | deny, naming the cause |
| `hook-map.toml` unreadable or invalid (any call but Curia's own tools) | same |
| A matched rule's template names a field the call lacks | same |
| Recommend mode (any verdict) | same |
| The hook itself crashes or times out | the call runs (Codex fails open on hook errors) |

"Same" means the same as in Claude Code:

- `REVIEW_REQUIRED`: the reason names the decision ID and how to wait for approval.
- `REEVALUATE_REQUIRED`: that decision is skipped and the call evaluated afresh; the new verdict applies.
- `MAPPING_REQUIRED`: deny, naming the unregistered action or purpose.
- Invalid `hook-map.toml`: deny, naming the error and the file path.
- Missing template field: deny, naming the rule and the field.
- Recommend: no decision. Codex does not pass the hook's context text to the model, so in Codex the Recommend verdict
  is not shown at all; it is visible in Curia.

Where Codex differs from Claude Code:

- Codex has no "ask": the hook can only deny a call or say nothing, and Curia never approves a call on its own.
- A mapped call is denied when Curia is unreachable or the install is not linked or signed out.
- When the hook itself crashes or times out, Codex runs the call unchecked.
- `[features] hooks = false` in `~/.codex/config.toml` disables all hooks, Curia's included.

Unmapped calls run with no Curia record: Curia does not know they happened.

## Approval and retry

When Curia requires review, the call is denied with a message like:

```text
Curia requires review (decision <id>). Ask a reviewer to approve it in the Curia console, then retry the same call;
or call the Curia tool wait_for_action_approval with this ID.
```

After a reviewer approves the decision in the Curia console, retry the same call with the same parameters. The hook
finds the approved decision and lets the call run under it, without a new review. Codex can also call
`wait_for_action_approval` with the ID, which waits until the decision is approved or refused.

If the approval has gone stale (for example Curia's settings changed since), the hook evaluates the call again and the
new verdict applies.

## Execution and outcomes

When a gated call that Curia allowed has run, the hook records it in Curia as executed, with the tool's name and the
call's ID. It records Shadow and Recommend calls that ran too. A call that was denied is never recorded. If recording
fails, the hook writes one line to Codex's hook output and the call's result stands.

The hook does not record outcomes. When you know the business result, record it with the `record_outcome` tool and
the decision ID.

## Several Curia servers

The state directory holds one link and one `hook-map.toml` for one Curia server. For another server, log in with
another state directory:

```bash
uvx curia-mcp login --server https://<other-curia-host>/client --state-dir ~/.curia/<other-name>
```

The hook and the MCP server use one state directory at a time. To switch with the manual setup, change `--state-dir`
in the `hooks.json` commands and register the MCP server again (`codex mcp remove curia`, then `codex mcp add` with
the new directory). With the plugin, set `CURIA_MCP_STATE_DIR` before starting Codex.

## Uninstall

For the manual setup:

```bash
codex mcp remove curia
```

Then delete the two Curia entries from `~/.codex/hooks.json` (or the file, if it holds nothing else).

For the plugin:

```bash
codex plugin remove curia@curia
codex plugin marketplace remove curia
```

For both:

```bash
rm -rf ~/.curia/mcp-shaper-test
```

- `codex mcp remove curia` removes the MCP server registration from Codex.
- Deleting the `hooks.json` entries removes the hook from Codex.
- `codex plugin remove curia@curia` removes the plugin, its MCP server, its hooks and its local cache.
- `codex plugin marketplace remove curia` removes the marketplace from Codex.
- Deleting the state directory removes the stored link and your `hook-map.toml` from this computer.
- In your Curia console, unlink the install, so the link can no longer be used. Deleting the directory alone does not
  revoke it in Curia.

## Troubleshooting

- **"Curia MCP is not linked: run curia-mcp login".** The hook's state directory has no link. Log in with that state
  directory, or point the hook at the directory you linked (see Install).
- **"signed out: run curia-mcp login".** Curia no longer accepts the stored link, for example because it was
  unlinked in the console. Log in again.
- **`MAPPING_REQUIRED`.** The rule's action, or its purpose, is not registered in Curia for your account. Fix the
  rule, or register the action in Curia. No decision was created.
- **"Curia is unreachable".** Every mapped call is denied until Curia answers again; unmapped calls still run. Check
  the network and the server address in `<state-dir>/config.json`.
- **"hook-map.toml is invalid".** Every call except Curia's own tools is denied. Run
  `uvx curia-mcp hook check --state-dir <state-dir>`, fix the errors it prints, and check again.
- **The hook cannot start.** If uv is not on `PATH`, or the first `uvx` download has no network, the hook fails and
  Codex runs every call unchecked: mapped calls are not gated. Codex shows the failing hook in its output. Fix the
  cause, then check that a mapped call is denied again.
- **Nothing is gated at all.** Check that the hooks are trusted in `/hooks`, and that `[features] hooks = false` is not
  set.
