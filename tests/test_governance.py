"""The registry rule and the redactions shared by the MCP tools and the hook."""

from __future__ import annotations

from curia_mcp.governance import (
    agent_authorization_response,
    agent_decision_response,
    decision_id_of,
    governed_actions,
    mapping_required,
)


def test_registry_rule_filters_grants_and_controls() -> None:
    authority = {
        "grants": [
            {"id": "g1", "action": "deploy", "purpose": "release", "grantee": "Alice", "max_parameters": {"n": 1}},
            {"id": "g2", "action": "wildcard", "grantee": "*"},
            {"id": "g3", "action": "revoked", "grantee": "alice", "status": "REVOKED"},
            {"id": "g4", "action": "other", "grantee": "bob"},
            {"id": "g5", "action": "", "grantee": "alice"},
        ]
    }
    governance = {
        "controls": [
            {"id": "c1", "action": "pricing", "purpose": "update", "review_status": "APPROVED", "parameter": "price"},
            {"id": "c2", "action": "draft", "review_status": "PENDING"},
            {"id": "c3", "action": "disabled", "review_status": "APPROVED", "enabled": False},
            {"id": "c4", "action": "*", "review_status": "APPROVED"},
        ]
    }
    actions = governed_actions("alice", authority, governance)
    assert sorted(actions) == ["deploy", "pricing", "wildcard"]
    assert actions["deploy"]["purposes"] == {"release"}
    assert actions["deploy"]["parameter_names"] == {"n"}
    assert actions["wildcard"]["purposes"] == {"*"}
    assert actions["pricing"]["parameter_names"] == {"price"}
    assert actions["pricing"]["policy_ids"] == ["c1"]


def test_mapping_required_purpose_wildcard() -> None:
    catalog = {"actions": [{"action": "a", "purposes": ["*"]}]}
    assert mapping_required(catalog, "a", "anything") is None


def test_shadow_receipt_from_verdict_id_and_passthrough() -> None:
    full = {"operating_mode": "shadow", "verdict": {"verdict": "ALLOW", "decision_record_id": "v1"}}
    assert agent_decision_response(full)["decision_record_id"] == "v1"
    protect = {"operating_mode": "PROTECT", "verdict": {"verdict": "ALLOW"}}
    assert agent_decision_response(protect) is protect
    assert decision_id_of({}) is None
    shadow_enforced = {"operating_mode": "SHADOW", "enforced": True}
    assert agent_authorization_response(shadow_enforced) is shadow_enforced
