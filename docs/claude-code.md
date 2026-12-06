# Curia for Claude Code

This guide sets up Curia's plugin for Claude Code: Curia's MCP server and a hook that asks Curia before Claude Code
runs a tool call you have mapped to a Curia business action. It covers install, linking, mapping, what each verdict
does, approval, uninstall and troubleshooting.

The examples use a generic host, `https://<your-curia-host>/client`. The worked example is Curia's test server,
`https://curia-test.arrowmarkets.net/client`, with the state directory `~/.curia/mcp-shaper-test`.

## What the hook does and does not do

The plugin adds two things to Claude Code:

- **Curia's MCP server** (`curia`), with nine tools: `ask_curia`, `list_governed_actions`, `get_action_context`,
  `check_action`, `list_action_continuations`, `authorize_execution`, `wait_for_action_approval`, `record_execution`
  and `record_outcome`.
- **A hook** (`curia-mcp hook claude`) that runs before and after every tool call.

Before a tool call, the hook looks the call up in your mapping file, `hook-map.toml`. If a rule matches, the hook
asks Curia about the business action the rule names, and Curia's answer can stop the call. After a gated call has
run, the hook records it in Curia as executed.

What it does not do:

- It does not gate calls you have not mapped. An unmapped call runs as usual, with no Curia check and no Curia
  record.
- It never approves a call on its own. When Curia allows a call, the hook says nothing and Claude Code's normal
  permission prompts still apply.
- It never gates Curia's own MCP tools.
- It sends Curia only the business action, target, purpose and the parameters your rule names. It does not send a
  call's full input or output.
- It does not record outcomes. Record the business result of a call yourself with the `record_outcome` tool.

## Prerequisites

[uv](https://docs.astral.sh/uv/getting-started/installation/) is the only requirement. The plugin runs Curia through
`uvx`, which downloads the pinned `curia-mcp` package and, if needed, a suitable Python.

You also need an account on a Curia server, where you can approve the link in its console.

## Install

Add the marketplace and install the plugin:

```bash
claude plugin marketplace add Shapeshifter-Technologies/curia-mcp
claude plugin install curia@curia
```

Link this computer to your Curia server. Each Curia server gets its own state directory:

```bash
uvx curia-mcp login --server https://<your-curia-host>/client --state-dir ~/.curia/<name>
```

For Curia's test server:

```bash
uvx curia-mcp login --server https://curia-test.arrowmarkets.net/client --state-dir ~/.curia/mcp-shaper-test
```

Then point the plugin at that state directory. The plugin's `state_dir` option defaults to `~/.curia/mcp`; set it to
the directory you linked:

```bash
echo '{"state_dir": "~/.curia/mcp-shaper-test"}' | claude plugin configure curia@curia --values-stdin
```

In Claude Code you can also run `/plugin configure curia@curia`. `claude plugin configure curia@curia` without
`--values-stdin` shows the current value. Restart Claude Code after changing the option.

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

It prints your user, your account and `session_kind: client`. In Claude Code, `/mcp` lists the `curia` server as
connected.

## The mapping file

Curia's registry knows business actions, such as `deploy_service`, not agent tools, such as `Bash` or `Edit`. The
mapping file says which tool calls are which business action. In a future version this mapping may move into Curia
itself.

The file is `hook-map.toml` in the plugin's state directory, for example `~/.curia/mcp-shaper-test/hook-map.toml`.
Without it, every call is unmapped. Rules are checked in order and the first matching rule wins.

Run this after every edit:

```bash
uvx curia-mcp hook check --state-dir ~/.curia/mcp-shaper-test
```

It prints `hook-map.toml OK: <n> rules`, or each error with its rule. An invalid file makes the hook deny every tool
call except Curia's own tools, so check before you go back to work.

An example with one rule each for shell commands, file edits and another MCP server's tools:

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

| Situation | Claude Code |
|-----------|-------------|
| Unmapped call, or Curia's own MCP tool | no output, exit 0 |
| Shadow (any verdict) | no output (normal permission prompts apply) |
| Protect, `ALLOW` | no output (Curia never auto-approves) |
| Protect, `REVIEW_REQUIRED` | `permissionDecision: "deny"`, reason with the decision ID and how to wait |
| Protect, `BLOCK` or `MISSING_INFORMATION` | deny, Curia's reason |
| Approval reuse finds `REEVALUATE_REQUIRED` | that decision is skipped and the call evaluated afresh; the new verdict applies |
| `MAPPING_REQUIRED` (local or server) | deny, naming the unregistered action or purpose |
| Curia unreachable, not linked or signed out, or a 5xx, on a mapped call | deny, naming the cause |
| `hook-map.toml` unreadable or invalid (any call but Curia's own tools) | deny, naming the error and the file path |
| A matched rule's template names a field the call lacks | deny, naming the rule and the field |
| Recommend mode (any verdict) | no decision; the verdict and reason as agent context |
| The hook itself crashes or times out | blocked (`onFailure: "block"`) |

Unmapped calls run with no Curia record: Curia does not know they happened. Curia never approves a call on its own;
when it allows one, Claude Code decides as it would without the plugin.

In Recommend mode, Claude sees one line such as `Curia (Recommend): BLOCK for decision <id>: <reason>` and the call
is not blocked.

## Approval and retry

When Curia requires review, the call is denied with a message like:

```text
Curia requires review (decision <id>). Ask a reviewer to approve it in the Curia console, then retry the same call;
or call the Curia tool wait_for_action_approval with this ID.
```

After a reviewer approves the decision in the Curia console, retry the same call with the same parameters. The hook
finds the approved decision and lets the call run under it, without a new review. Claude can also call
`wait_for_action_approval` with the ID, which waits until the decision is approved or refused.

If the approval has gone stale (for example Curia's settings changed since), the hook evaluates the call again and the
new verdict applies.

## Execution and outcomes

When a gated call that Curia allowed has run, the hook records it in Curia as executed, with the tool's name and the
call's ID. It records Shadow and Recommend calls that ran too. A call that was denied is never recorded. If recording
fails, the hook writes one line to Claude Code's hook output and the call's result stands.

The hook does not record outcomes. When you know the business result, record it with the `record_outcome` tool and
the decision ID.

## Several Curia servers

The state directory holds one link and one `hook-map.toml` for one Curia server. For another server, log in with
another state directory:

```bash
uvx curia-mcp login --server https://<other-curia-host>/client --state-dir ~/.curia/<other-name>
```

The plugin uses one state directory at a time: switch it with
`echo '{"state_dir": "~/.curia/<other-name>"}' | claude plugin configure curia@curia --values-stdin` and restart
Claude Code.

## Uninstall

```bash
claude plugin uninstall curia@curia
claude plugin marketplace remove curia
rm -rf ~/.curia/mcp-shaper-test
```

- `claude plugin uninstall curia@curia` removes the plugin, its MCP server and its hooks from Claude Code, and its
  saved `state_dir` option.
- `claude plugin marketplace remove curia` removes the marketplace from Claude Code.
- Deleting the state directory removes the stored link and your `hook-map.toml` from this computer.
- In your Curia console, unlink the install, so the link can no longer be used. Deleting the directory alone does not
  revoke it in Curia.

## Troubleshooting

- **"Curia MCP is not linked: run curia-mcp login".** The plugin's state directory has no link. Log in with that
  state directory, or point the plugin at the directory you linked (see Install).
- **"signed out: run curia-mcp login".** Curia no longer accepts the stored link, for example because it was
  unlinked in the console. Log in again.
- **`MAPPING_REQUIRED`.** The rule's action, or its purpose, is not registered in Curia for your account. Fix the
  rule, or register the action in Curia. No decision was created.
- **"Curia is unreachable".** Every mapped call is denied until Curia answers again; unmapped calls still run. Check
  the network and the server address in `<state-dir>/config.json`.
- **"hook-map.toml is invalid".** Every call except Curia's own tools is denied. Run
  `uvx curia-mcp hook check --state-dir <state-dir>`, fix the errors it prints, and check again.
- **Every tool call is blocked with a hook error.** The hook itself cannot start or keeps timing out, and the plugin
  blocks calls when the hook fails. Disable the plugin to get going again, then fix the cause (for example, uv not on
  `PATH`, or no network for the first `uvx` download):

  ```bash
  claude plugin disable curia@curia
  ```

  Re-enable it with `claude plugin enable curia@curia`.
