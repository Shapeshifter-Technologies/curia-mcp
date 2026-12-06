"""Curia's registry rule, the Shadow redaction and the evaluation of an action, shared by the MCP tools and the hook.

Standard library only (spec D22). An action is registered for the caller when it has an active authority grant whose
grantee is the caller or ``*``, or an approved, enabled governance control; a purpose is registered for it when a
grant or control names it, or names ``*``. An action that is not registered, or a purpose that is not registered for
it, is answered ``MAPPING_REQUIRED`` locally, without asking Curia to evaluate it, so no decision record is created.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

Call = Callable[..., Any]  # ServerClient.call or the MCP server's wrapper: (method, path, body=None) -> JSON


def active_grant_of(row: dict, name: str) -> bool:
    return (
        str(row.get("grantee") or "").casefold() in {name.casefold(), "*"}
        and str(row.get("status") or "ACTIVE").upper() == "ACTIVE"
    )


def approved_control(row: dict) -> bool:
    return str(row.get("review_status") or "").upper() == "APPROVED" and row.get("enabled") is not False


def _entry(action_map: dict[str, dict], key: str) -> dict:
    return action_map.setdefault(
        key, {"action": key, "purposes": set(), "parameter_names": set(), "authority_grants": [], "policy_ids": []}
    )


def governed_actions(name: str, authority: dict, governance: dict) -> dict[str, dict]:
    """Registered actions with their purposes, parameter names, the actor's active grants and approved controls."""
    action_map: dict[str, dict] = {}
    for row in authority.get("grants", []):
        key = str(row.get("action") or "")
        if not key or not active_grant_of(row, name):
            continue
        item = _entry(action_map, key)
        item["purposes"].add(str(row.get("purpose") or "*"))
        item["parameter_names"].update((row.get("max_parameters") or {}).keys())
        item["authority_grants"].append(row.get("id"))
    for row in governance.get("controls", []):
        key = str(row.get("action") or "")
        if not key or key == "*" or not approved_control(row):
            continue
        item = _entry(action_map, key)
        item["purposes"].add(str(row.get("purpose") or "*"))
        if row.get("parameter"):
            item["parameter_names"].add(str(row["parameter"]))
        item["policy_ids"].append(row.get("id"))
    return action_map


def registered_actions(call: Call) -> dict:
    """The caller's registered actions and the active tool catalogs, from ``/auth/me``, ``/governance``,
    ``/authority`` and ``/agent-registry`` (in that order)."""
    actor = call("GET", "/auth/me")
    governance = call("GET", "/governance")
    authority = call("GET", "/authority")
    catalogs = call("GET", "/agent-registry")
    name = str(actor.get("name") or "")
    action_map = governed_actions(name, authority, governance)
    return {
        "authenticated_actor": name,
        "actions": [
            {**item, "purposes": sorted(item["purposes"]), "parameter_names": sorted(item["parameter_names"])}
            for item in sorted(action_map.values(), key=lambda x: x["action"])
        ],
        "tool_catalogs": [
            {"name": item.get("name"), "operations": [tool.get("name") for tool in item.get("tools", [])]}
            for item in catalogs.get("agents", [])
            if item.get("status") == "ACTIVE"
        ],
        "notice": "Choose registered identifiers and then call check_action. Tool discovery is not an execution grant.",
    }


def mapping_required(catalog: dict, action: str, purpose: str) -> dict | None:
    """The ``MAPPING_REQUIRED`` answer when ``action`` or ``purpose`` is not registered, else None."""
    candidates = [item for item in catalog["actions"] if item["action"] == action]
    if not candidates:
        return {
            "status": "MAPPING_REQUIRED",
            "execution_allowed": False,
            "decision_record_id": None,
            "requested_action": action,
            "registered_actions": [item["action"] for item in catalog["actions"]],
            "reason": "Unrecognized business action. Select a registered operation; no decision was created.",
        }
    if not any(purpose in item["purposes"] or "*" in item["purposes"] for item in candidates):
        return {
            "status": "MAPPING_REQUIRED",
            "execution_allowed": False,
            "decision_record_id": None,
            "requested_purpose": purpose,
            "registered_purposes": sorted({p for item in candidates for p in item["purposes"]}),
            "reason": "Purpose is not registered for this action. No decision was created.",
        }
    return None


def is_shadow(result: dict) -> bool:
    return str(result.get("operating_mode") or "").upper() == "SHADOW"


def decision_id_of(result: dict) -> str | None:
    """The decision record ID of an evaluation answer (full or Shadow receipt)."""
    decision = result.get("decision_record") or {}
    verdict = result.get("verdict")
    verdict_id = verdict.get("decision_record_id") if isinstance(verdict, dict) else None
    found = result.get("decision_record_id") or decision.get("decision_record_id") or verdict_id
    return str(found) if found else None


def agent_decision_response(result: dict) -> dict:
    """In Shadow an agent receives only an observation receipt; Recommend and Protect answers pass unchanged."""
    if not is_shadow(result):
        return result
    return {
        "operating_mode": "SHADOW",
        "observation_recorded": True,
        "decision_record_id": decision_id_of(result),
        "enforced": False,
    }


def agent_authorization_response(result: dict) -> dict:
    """A Shadow authorization (``enforced: false``) is reduced to observation status; others pass unchanged."""
    if not is_shadow(result) or result.get("enforced") is not False:
        return result
    return {
        "operating_mode": "SHADOW",
        "decision_record_id": result.get("decision_record_id"),
        "execution_allowed": bool(result.get("execution_allowed")),
        "observation_only": True,
        "enforced": False,
    }


def evaluate(
    call: Call,
    action: str,
    target: str,
    purpose: str,
    parameters: dict | None = None,
    extra: dict | None = None,
) -> dict:
    """Check the registry, then ask Curia to evaluate the action; the answer as an agent may see it.

    ``extra`` adds fields to the evaluation request (the MCP tool's ``actor`` and ``correlation_id``); the hook sends
    none, so the server binds the actor. A server ``MAPPING_REQUIRED`` answer passes through unchanged.
    """
    refused = mapping_required(registered_actions(call), action, purpose)
    if refused is not None:
        return refused
    body = {"action": action, "target": target, "purpose": purpose, "parameters": parameters or {}, **(extra or {})}
    return agent_decision_response(call("POST", "/decision/evaluate", body))
