# curia-mcp

Curia's MCP server and pre-action hooks for Claude Code and Codex. With it, a coding agent can ask Curia before it
runs a tool call that you have mapped to a Curia business action, and Curia's answer can stop the call.

## Get started

Pick the guide for your agent. Each covers install, linking, the mapping file, what each verdict does, approval,
uninstall and troubleshooting:

- [Curia for Claude Code](docs/claude-code.md) (uninstall: [Uninstall](docs/claude-code.md#uninstall))
- [Curia for Codex](docs/codex.md) (uninstall: [Uninstall](docs/codex.md#uninstall))

The package is published on PyPI as [`curia-mcp`](https://pypi.org/project/curia-mcp/). You need only
[uv](https://docs.astral.sh/uv/getting-started/installation/); uv provides Python 3.11 or later if you have none. The
guides run the pinned release:

```bash
uvx curia-mcp@0.1.0 --help
```

## How it works

### Architecture

Both agents run the same `curia-mcp` package on your computer. Only how it is wired into each agent differs.

```mermaid
flowchart LR
    subgraph CC["Claude Code"]
        CCP["Plugin curia@curia<br/>(claude plugin install)"]
        CCH["PreToolUse and PostToolUse hooks<br/>uvx curia-mcp@0.1.0 hook claude"]
        CCM["MCP server 'curia'<br/>uvx curia-mcp@0.1.0"]
        CCP --> CCH
        CCP --> CCM
    end

    subgraph CX["Codex (CLI and desktop app)"]
        CXH["~/.codex/hooks.json: PreToolUse and PostToolUse<br/>uvx curia-mcp@0.1.0 hook codex"]
        CXM["MCP server 'curia'<br/>codex mcp add curia -- uvx curia-mcp@0.1.0"]
    end

    subgraph Local["This computer: state directory (default ~/.curia/mcp)"]
        CFG["config.json<br/>server URL and client session<br/>(written by curia-mcp login)"]
        MAP["hook-map.toml<br/>tool call to business action"]
    end

    subgraph Server["Curia server"]
        EVAL["Registry check and evaluation<br/>(as check_action)"]
        EXEC["Record execution"]
        TOOLS["Ask, action context, approvals,<br/>record outcome"]
    end

    CCH --> MAP
    CXH --> MAP
    CCH --> CFG
    CXH --> CFG
    CCM --> CFG
    CXM --> CFG
    CCH -- "before the call" --> EVAL
    CXH -- "before the call" --> EVAL
    CCH -- "after the call" --> EXEC
    CXH -- "after the call" --> EXEC
    CCM -- "agent calls Curia's tools" --> TOOLS
    CXM -- "agent calls Curia's tools" --> TOOLS
```

The differences that matter:

| | Claude Code | Codex |
| --- | --- | --- |
| Setup | the `curia@curia` plugin adds the hook and the MCP server in one install | manual: entries in `~/.codex/hooks.json` and `codex mcp add` (the plugin path is still pending) |
| Which state directory | the plugin's `state_dir` option | `--state-dir` on each command, else `CURIA_MCP_STATE_DIR`, else `~/.curia/mcp` |
| Curia unreachable, not linked or signed out, on a mapped call | denied | denied |
| The hook itself crashes or times out | the call is blocked (`onFailure: "block"`) | the call runs unchecked (Codex fails open on hook errors) |
| Recommend mode | the agent sees a line with Curia's verdict and reason | nothing is shown to the agent |
| Turning hooks off | `claude plugin disable curia@curia` | `[features] hooks = false` turns off all Codex hooks |

### The pieces

`curia-mcp` is one command with three jobs:

- **`curia-mcp login`** links this computer to your Curia user. It prints a short code and a link to your Curia
  console's `/link` page; you approve the code there. It then stores only the server URL and the client session in
  `config.json` in the state directory (`--state-dir`, else `CURIA_MCP_STATE_DIR`, else `~/.curia/mcp`), readable by
  you only. Everything else calls Curia with this session, as you.
- **`curia-mcp hook claude`** and **`curia-mcp hook codex`** are the hook. The agent runs it before every tool call
  (PreToolUse) and after it (PostToolUse). It reads the mapping file, `hook-map.toml`, from the same state directory.
- **`curia-mcp`** with no command is an MCP server over stdio. It gives the agent Curia's tools: `ask_curia`,
  `list_governed_actions`, `get_action_context`, `check_action`, `list_action_continuations`, `authorize_execution`,
  `wait_for_action_approval`, `record_execution` and `record_outcome`. The agent calls these itself, for example to
  ask Curia a question or to record the business outcome of an action.

The guides set up all three: you run `login` once per Curia server, then the Claude Code plugin adds the hook and the
MCP server in one install; for Codex you add a `hooks.json` entry and a `codex mcp add` registration.

### What happens on a tool call

```mermaid
sequenceDiagram
    participant Agent as Agent (Claude Code or Codex)
    participant Hook as curia-mcp hook
    participant Map as hook-map.toml
    participant Curia as Curia server

    Agent->>Hook: PreToolUse: tool name and input
    Hook->>Map: find the first matching rule
    alt no rule matches, or one of Curia's own tools
        Hook-->>Agent: no answer: the call runs as usual, Curia is not contacted
    else a rule matches
        Hook->>Curia: an approved decision for this exact call?
        Hook->>Curia: is the action and purpose registered for me?
        Hook->>Curia: evaluate action, target, purpose, parameters
        Curia-->>Hook: verdict and decision ID
        Hook-->>Agent: deny with a reason, or no answer
    end
    Agent->>Agent: runs the call if it was not denied
    Agent->>Hook: PostToolUse
    Hook->>Curia: record the decision as executed (tool name and call ID only)
```

Step by step, for one tool call:

1. The agent sends the hook the tool's name and input, for example `Bash` with `git push origin main`.
2. Curia's own MCP tools pass at once. Otherwise the hook reads `hook-map.toml`. If the file is unreadable or invalid,
   the call is denied (every call except Curia's own tools is, until you fix the file).
3. If no rule matches, the call is **unmapped**: the hook answers nothing, never contacts Curia, and the call runs
   with no Curia record.
4. If a rule matches, it turns the call into a business action: `action`, `target`, `purpose` and `parameters`.
5. **Approval reuse.** If a reviewer has already approved a decision for the same action, target, purpose and exact
   parameters, and it has not been executed, the call runs under that decision with no new review. A stale approval
   (`REEVALUATE_REQUIRED`) is skipped and the call is evaluated afresh.
6. **Registry check.** If the action, or its purpose, is not registered in Curia for you, the call is denied with
   `MAPPING_REQUIRED` and no decision is created. Curia's server may also answer `MAPPING_REQUIRED`; it is denied the
   same way.
7. **Evaluation.** The hook asks Curia to evaluate the action, the same evaluation the `check_action` tool uses. The
   hook sends no actor: Curia takes it from your linked session.
8. The hook turns Curia's answer into the agent's own hook answer (below).
9. After a call that ran under a Curia decision, the PostToolUse hook records that decision as executed, with only
   the tool's name and the call's ID. A denied call is never recorded. The hook does not record outcomes; the agent
   or you do that with `record_outcome`.

### What Curia's answer does

The hook can only deny a call or say nothing. It never approves a call: when Curia allows one, the agent's normal
permission prompts or approval settings still decide.

| Curia's answer | What the hook does |
| --- | --- |
| Shadow mode (any verdict) | says nothing; Curia records what it would have decided |
| Recommend mode (any verdict) | does not stop the call; in Claude Code the agent sees one line with the verdict and reason, in Codex nothing is shown |
| Protect, `ALLOW` | says nothing |
| Protect, `REVIEW_REQUIRED` | denies, giving the decision ID: approve it in the Curia console, then retry the same call (or wait with `wait_for_action_approval`) |
| Protect, `BLOCK` or `MISSING_INFORMATION` | denies with Curia's reason |
| `MAPPING_REQUIRED` | denies, naming the action or purpose that is not registered |

When something goes wrong:

- **Curia unreachable, not linked, signed out, or a server error, on a mapped call:** the call is denied, in both
  agents, naming the cause. Unmapped calls still run.
- **The hook itself crashes or times out:** Claude Code blocks the call (the plugin sets `onFailure: "block"`). Codex
  runs the call unchecked: it fails open on hook errors.

The guides' Verdicts sections give the full table for each agent.

## Why a mapping file is needed

An agent and Curia talk about different things.

The agent's tool call is only a tool name and its input:

- `Bash` with the command `git push origin main`
- `Edit` of `config/prod.yaml`
- `mcp__ads__set_budget` with a campaign and an amount

Curia decides about governed business actions: which **action** (for example `deploy_service`), on which **target**
(`prod`), for which **purpose** (`release`), with which parameters. Its registry knows `deploy_service`; it does not
know `Bash` or `Edit`, and a shell command alone does not say what it is for. Something has to translate the tool call
into a business action, and that is `hook-map.toml`.

Each rule names the tool calls it matches and the business action they are. From
[`examples/hook-map.toml`](examples/hook-map.toml):

```toml
version = 1

[[rule]]
name = "production deploys"
tool = "Bash"
command_regex = "^kubectl apply .* -n prod\\b"   # searched in the command
action = "deploy_service"                         # a registered Curia action
target = "prod"
purpose = "release"
[rule.parameters]
command = "{command}"                             # {field} is replaced by tool_input's field

[[rule]]
name = "pricing config edits"
tool_regex = "^(Edit|Write|MultiEdit|apply_patch)$"
path_glob = "config/pricing/*"
action = "change_pricing"
target = "pricing-config"
purpose = "pricing_update"
```

With these rules, `Bash: kubectl apply -f app.yaml -n prod` becomes "`deploy_service` on `prod` for `release`", and an
edit of `config/pricing/eu.yaml` becomes "`change_pricing` on `pricing-config` for `pricing_update`". A
`git push origin main` matches neither rule, so it runs ungated and unrecorded until you add a rule for it.

Rules are checked in order and the first match wins. Check the file after every edit with
`uvx curia-mcp@0.1.0 hook check --state-dir <state-dir>`.

The mapping must name real Curia identifiers. Curia refuses an action, or a purpose, that is not registered for you
(`MAPPING_REQUIRED`), so a typo or an unregistered action denies the call rather than letting it through.
`list_governed_actions` lists what is registered.

For now the mapping file lives on each computer, in the state directory. Managing the mapping centrally in Curia is
possible future work; this package does not do it yet.

## Run without the guides

```bash
uvx curia-mcp login --server https://<your-curia-host>/client --state-dir ~/.curia/mcp
uvx curia-mcp --state-dir ~/.curia/mcp          # the MCP server, over stdio
```

Pin a version with `uvx curia-mcp@<version> ...`. If the PyPI release is not available, run the same commands from a
git tag of this repository instead:

```bash
uvx --from git+https://github.com/Shapeshifter-Technologies/curia-mcp@v<version> curia-mcp --help
```

## Canonical copy

This public package is the canonical Curia MCP server and hook. Curia's private repository still carries an older
copy of the bridge; where the two differ, this package wins.

## Development

See `AGENTS.md` for the commands (`make help`). Releases are published from a `v<version>` tag by
`.github/workflows/release.yml` with PyPI trusted publishing.

## Licence

MIT; see `LICENSE`.
