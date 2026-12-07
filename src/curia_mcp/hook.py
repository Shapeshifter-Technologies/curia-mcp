"""``curia-mcp hook claude|codex|check``: Curia's pre-action hooks. Standard library only (spec D22).

For a PreToolUse call the hook decides an agent-neutral ``Outcome``: no decision, or deny with a reason, plus the
decision ID to remember and, in Recommend mode, a context line. The order: Curia's own MCP tools pass silently; then
the mapping (an invalid ``hook-map.toml`` denies); an unmapped call passes without contacting Curia; a mapped call runs
under a matching approved decision if there is one, else it is checked against the registry and evaluated by Curia.
Curia never approves a call: the best a call gets is no decision.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TypeVar

from . import governance, hookmap, pending
from .client import CuriaError, ServerClient, state_dir

OWN_TOOL_PREFIXES = ("mcp__curia__", "mcp__plugin_curia_curia__")
REQUEST_TIMEOUT = 15.0  # seconds per Curia request of the hook (spec §2.3)
REUSE_LISTING = "/decision/continuations?limit=100"
T = TypeVar("T")


@dataclass(frozen=True)
class Outcome:
    """``deny`` is the reason when the call is denied; otherwise the call gets no decision. ``decision_id`` is the
    Curia decision a call that runs is executed under; ``context`` is the Recommend line for the model."""

    deny: str | None = None
    decision_id: str | None = None
    context: str | None = None


def as_dict(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def is_own_tool(tool_name: str) -> bool:
    return tool_name.startswith(OWN_TOOL_PREFIXES)


def unavailable_reason(exc: CuriaError) -> str:
    """Why a mapped call is denied when Curia cannot evaluate it (D29, §10 item 17)."""
    if exc.reason in ("not_linked", "signed_out"):
        return f"Curia blocked this call: {exc}."
    if exc.reason == "unreachable":
        return f"Curia blocked this call: Curia is unreachable ({exc})."
    if exc.status is not None and exc.status >= 500:
        return f"Curia blocked this call: Curia server error (HTTP {exc.status})."
    return f"Curia blocked this call: Curia refused the request (HTTP {exc.status})."


def _mapping_reason(answer: dict, mapped: hookmap.Mapped) -> str:
    where = f'(hook-map.toml rule "{mapped.rule.name}")'
    if "requested_purpose" in answer:
        what = f'purpose "{answer["requested_purpose"]}" is not registered for action "{mapped.action}"'
    else:
        what = f'action "{answer.get("requested_action", mapped.action)}" is not registered in Curia'
    return f"Curia: MAPPING_REQUIRED: {what} {where}; no decision was created."


def review_reason(decision_id: str | None) -> str:
    return (
        f"Curia requires review (decision {decision_id}). Ask a reviewer to approve it in the Curia console, then "
        "retry the same call; or call the Curia tool wait_for_action_approval with this ID."
    )


def verdict_outcome(answer: dict, mapped: hookmap.Mapped) -> Outcome:
    """The outcome of Curia's evaluation answer (the decision table, spec §2.3)."""
    if answer.get("status") == "MAPPING_REQUIRED":
        return Outcome(deny=_mapping_reason(answer, mapped))
    decision_id = governance.decision_id_of(answer)
    if governance.is_shadow(answer):
        return Outcome(decision_id=decision_id)
    assessment = as_dict(answer.get("verdict"))
    verdict, reason = assessment.get("verdict"), assessment.get("reason")
    if str(answer.get("operating_mode") or "").upper() == "RECOMMEND":
        line = f"Curia (Recommend): {verdict} for decision {decision_id}: {reason}"
        return Outcome(decision_id=decision_id, context=line)
    if verdict == "ALLOW":
        return Outcome(decision_id=decision_id)
    if verdict == "REVIEW_REQUIRED":
        return Outcome(deny=review_reason(decision_id))
    if verdict in ("BLOCK", "MISSING_INFORMATION"):
        return Outcome(deny=f"Curia: {verdict} (decision {decision_id}): {reason}")
    return Outcome(deny=f"Curia blocked this call: unexpected answer (verdict {verdict!r}, decision {decision_id}).")


def _candidates(listing: object, mapped: hookmap.Mapped) -> list[dict]:
    """Approved, unexecuted decisions for the call's action, target and purpose, newest first."""
    wanted = (mapped.action, mapped.target, mapped.purpose)
    items = [
        item
        for item in as_dict(listing).get("items") or []
        if isinstance(item, dict)
        and item.get("state") == "APPROVED_RECHECK_REQUIRED"
        and (item.get("action"), item.get("target"), item.get("purpose")) == wanted
    ]
    return sorted(items, key=lambda item: str(item.get("created_at") or ""), reverse=True)


def reuse(client: ServerClient, mapped: hookmap.Mapped) -> Outcome | None:
    """Approval reuse (D13, D30): the outcome under an approved decision with the call's exact parameters, or None to
    evaluate afresh. Continuations carry no parameters, so each candidate's are read from ``/decision/authorize``."""
    for item in _candidates(client.call("GET", REUSE_LISTING), mapped):
        decision_id = str(item.get("decision_record_id"))
        authorization = as_dict(client.call("POST", "/decision/authorize", {"decision_record_id": decision_id}))
        if (as_dict(authorization.get("action_request")).get("parameters") or {}) != mapped.parameters:
            continue
        if authorization.get("execution_allowed") is True:
            return Outcome(decision_id=decision_id)
        if authorization.get("status") == "NOT_READY":
            return Outcome(deny=f"Curia: NOT_READY (decision {decision_id}): {authorization.get('reason')}")
        # REEVALUATE_REQUIRED (D30) or any other refusal: skip this decision.
    return None


def gate(client: ServerClient, mapped: hookmap.Mapped) -> Outcome:
    """Decide a mapped call: approval reuse first, then the local registry check and ``POST /decision/evaluate``
    (no actor: the server binds it)."""
    reused = reuse(client, mapped)
    if reused is not None:
        return reused
    answer = governance.evaluate(client.call, mapped.action, mapped.target, mapped.purpose, mapped.parameters)
    return verdict_outcome(answer, mapped)


def decide(event: dict, directory: Path) -> Outcome:
    """The PreToolUse outcome of one tool call."""
    tool_name = event["tool_name"]
    tool_input = as_dict(event.get("tool_input"))
    if is_own_tool(tool_name):
        return Outcome()
    hook_map = hookmap.load(directory)
    if hook_map.errors:
        return Outcome(deny=f"Curia: {hook_map.path} is invalid: {hook_map.errors[0]} (run curia-mcp hook check).")
    rule = hookmap.first_match(hook_map, tool_name, tool_input, event.get("cwd"))
    if rule is None:
        return Outcome()
    try:
        mapped = hookmap.apply(rule, tool_input)
    except hookmap.TemplateError as exc:
        return Outcome(deny=f"Curia: hook-map.toml {exc}.")
    try:
        return gate(ServerClient.from_config(directory, REQUEST_TIMEOUT), mapped)
    except CuriaError as exc:
        return Outcome(deny=unavailable_reason(exc))
    except ValueError as exc:  # an unusable server URL in config.json
        return Outcome(deny=f"Curia blocked this call: {exc}.")


def render(agent: str, outcome: Outcome) -> str | None:
    """The agent's native PreToolUse answer, or None for no decision (nothing on stdout).

    Both agents read ``hookSpecificOutput.permissionDecision`` (V1; Codex's own schema has the same nesting). The hook
    never answers ``allow`` or ``ask``. The Recommend line goes to Claude Code as ``additionalContext``; Codex accepts
    that field but did not pass it to the model in V7, so Codex gets no Recommend context.
    """
    if outcome.deny is not None:
        decision = {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": outcome.deny,
        }
        return json.dumps({"hookSpecificOutput": decision})
    if outcome.context is not None and agent == "claude":
        return json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": outcome.context}})
    return None


def read_event(text: str) -> dict:
    """The hook's JSON input; raises ValueError when it is not an object with a string ``tool_name``."""
    event = json.loads(text)
    if not isinstance(event, dict) or not isinstance(event.get("tool_name"), str):
        raise ValueError("the hook input has no tool_name")
    return event


def _pending_safely(update: Callable[..., T], *args: object) -> T | None:
    """Run a ``pending`` update; a file error is one stderr line (the call's decision stands, only its execution
    goes unrecorded)."""
    try:
        return update(*args)
    except OSError as exc:
        print(f"curia-mcp hook: could not update {pending.FILENAME}: {exc}", file=sys.stderr)
        return None


def record_execution(directory: Path, event: dict) -> None:
    """PostToolUse: record a gated call that ran as executed on its remembered decision (D14, D32). Sends only the
    tool's name and call ID, never its input or output. A failure is one stderr line and never blocks the agent."""
    tool_use_id = event.get("tool_use_id")
    if not isinstance(tool_use_id, str):
        _pending_safely(pending.prune, directory)
        return
    decision_id = _pending_safely(pending.take, directory, tool_use_id)
    if decision_id is None:
        return
    details = {"tool_name": event["tool_name"], "tool_use_id": tool_use_id}
    body = {"decision_record_id": decision_id, "status": "EXECUTED", "details": details}
    try:
        ServerClient.from_config(directory, REQUEST_TIMEOUT).call("POST", "/decision/execution", body)
    except (CuriaError, ValueError) as exc:
        print(f"curia-mcp hook: could not record the execution of decision {decision_id}: {exc}", file=sys.stderr)


def before_tool(agent: str, directory: Path, event: dict) -> str | None:
    """PreToolUse: decide, remember the decision of a call that will run, and return the agent's answer."""
    outcome = decide(event, directory)
    tool_use_id = event.get("tool_use_id")
    if outcome.deny is None and outcome.decision_id is not None and isinstance(tool_use_id, str):
        _pending_safely(pending.remember, directory, tool_use_id, outcome.decision_id)
    else:
        _pending_safely(pending.prune, directory)
    return render(agent, outcome)


def run_agent(agent: str, directory: Path, text: str) -> int:
    """One hook run: read the event and answer it. Exit 1 means the hook itself failed."""
    try:
        event = read_event(text)
    except ValueError as exc:
        print(f"curia-mcp hook {agent}: invalid input: {exc}", file=sys.stderr)
        return 1
    name = event.get("hook_event_name", "PreToolUse")
    if name == "PostToolUse":
        record_execution(directory, event)
    elif name == "PreToolUse":
        answer = before_tool(agent, directory, event)
        if answer is not None:
            print(answer)
    return 0


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="curia-mcp hook", description="Curia's pre-action hooks")
    ap.add_argument(
        "command",
        choices=("claude", "codex", "check"),
        help="claude/codex: answer one hook event read from stdin; check: validate hook-map.toml",
    )
    ap.add_argument("--state-dir", help="the state directory (default CURIA_MCP_STATE_DIR or ~/.curia/mcp)")
    return ap


def main(argv: list[str]) -> int:
    args = _parser().parse_args(argv)
    directory = state_dir(args.state_dir)
    if args.command != "check":
        return run_agent(args.command, directory, sys.stdin.read())
    status, lines = hookmap.check(directory)
    for line in lines:
        print(line)
    return status
