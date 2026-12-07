"""AH9: approval reuse against the fake Curia."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from curia_mcp.hook import Outcome, decide
from tests.agent_fixtures import fixture
from tests.fake_curia import FakeCuria, Reply, Request
from tests.hook_support import answer, evaluate_with, setup_map

PARAMS = {"command": "kubectl apply -f deploy.yaml -n prod"}
REGISTRY = ["GET /auth/me", "GET /governance", "GET /authority", "GET /agent-registry"]


def item(decision_id: str, created_at: str, state: str = "APPROVED_RECHECK_REQUIRED", **over: str) -> dict:
    base = {"action": "deploy_service", "target": "prod", "purpose": "release"}
    return {"decision_record_id": decision_id, "created_at": created_at, "state": state, **base, **over}


def authorization(decision_id: str, parameters: dict, allowed: bool = True, status: str = "APPROVED") -> dict:
    return {
        "decision_record_id": decision_id,
        "execution_allowed": allowed,
        "status": status,
        "reason": f"reason of {decision_id}",
        "action_request": {"action": "deploy_service", "parameters": parameters},
    }


def script(fake: FakeCuria, items: list[dict], authorizations: dict[str, dict]) -> None:
    fake.routes[("GET", "/decision/continuations")] = Reply(body={"items": items, "count": len(items)})

    def authorize(request: Request) -> Reply:
        return Reply(body=authorizations[request.body["decision_record_id"]])

    fake.routes[("POST", "/decision/authorize")] = authorize


@pytest.fixture
def mapped_state(state: Path, fake: FakeCuria) -> Path:
    setup_map(state, fake)
    return state


def call(agent: str = "claude") -> dict:
    return fixture(agent, "pre", "bash-mapped")


def authorized_ids(fake: FakeCuria) -> list[str]:
    return [r.body["decision_record_id"] for r in fake.calls("POST", "/decision/authorize")]


def test_first_request_lists_continuations_with_limit_100(mapped_state: Path, fake: FakeCuria) -> None:
    evaluate_with(fake, answer("PROTECT", "ALLOW"))
    decide(call(), mapped_state)
    first = fake.requests[0]
    assert (first.method, first.path, first.query) == ("GET", "/decision/continuations", {"limit": ["100"]})
    assert fake.sequence() == ["GET /decision/continuations", *REGISTRY, "POST /decision/evaluate"]


def test_only_matching_approved_items_newest_first_until_parameters_match(mapped_state: Path, fake: FakeCuria) -> None:
    items = [
        item("d-old", "2026-12-01T10:00:00Z"),
        item("d-other-target", "2026-12-06T09:00:00Z", target="staging"),
        item("d-awaiting", "2026-12-06T09:30:00Z", state="AWAITING_REVIEW"),
        item("d-new", "2026-12-05T10:00:00Z"),
        item("d-newest", "2026-12-06T10:00:00Z"),
    ]
    script(
        fake,
        items,
        {
            "d-newest": authorization("d-newest", {"command": "something else"}),
            "d-new": authorization("d-new", PARAMS),
            "d-old": authorization("d-old", PARAMS),
        },
    )
    assert decide(call(), mapped_state) == Outcome(decision_id="d-new")
    assert authorized_ids(fake) == ["d-newest", "d-new"]
    assert fake.calls("POST", "/decision/evaluate") == []


def test_parameters_compared_as_json_ignoring_key_order(state: Path, fake: FakeCuria) -> None:
    setup_map(state, fake)
    text = (
        (state / "hook-map.toml")
        .read_text()
        .replace('command = "{command}"', 'command = "{command}"\nnamespace = "prod"')
    )
    (state / "hook-map.toml").write_text(text)
    stored = json.loads('{"namespace": "prod", "command": "kubectl apply -f deploy.yaml -n prod"}')
    script(fake, [item("d1", "2026-12-06T10:00:00Z")], {"d1": authorization("d1", stored)})
    assert decide(call("codex"), state) == Outcome(decision_id="d1")


@pytest.mark.parametrize(
    "items",
    [
        [],
        [item("d1", "2026-12-06T10:00:00Z", target="staging")],
        [item("d1", "2026-12-06T10:00:00Z", purpose="hotfix")],
        [item("d1", "2026-12-06T10:00:00Z", state="AWAITING_REVIEW")],
        [item("d1", "2026-12-06T10:00:00Z", state="RECONCILIATION_REQUIRED")],
    ],
)
def test_no_match_continues_with_registry_and_evaluation(
    mapped_state: Path, fake: FakeCuria, items: list[dict]
) -> None:
    script(fake, items, {})
    evaluate_with(fake, answer("PROTECT", "ALLOW", "dec-fresh"))
    assert decide(call(), mapped_state) == Outcome(decision_id="dec-fresh")
    assert fake.calls("POST", "/decision/authorize") == []
    assert len(fake.calls("POST", "/decision/evaluate")) == 1


def test_other_parameters_continue_with_evaluation(mapped_state: Path, fake: FakeCuria) -> None:
    script(fake, [item("d1", "2026-12-06T10:00:00Z")], {"d1": authorization("d1", {"command": "other"})})
    evaluate_with(fake, answer("PROTECT", "REVIEW_REQUIRED", "dec-fresh"))
    outcome = decide(call(), mapped_state)
    assert outcome.deny is not None and "dec-fresh" in outcome.deny


def test_not_ready_is_denied_without_new_evaluation(mapped_state: Path, fake: FakeCuria) -> None:
    script(
        fake,
        [item("d1", "2026-12-06T10:00:00Z")],
        {"d1": authorization("d1", PARAMS, allowed=False, status="NOT_READY")},
    )
    outcome = decide(call(), mapped_state)
    assert outcome.deny is not None and "NOT_READY" in outcome.deny and "reason of d1" in outcome.deny
    assert fake.calls("POST", "/decision/evaluate") == []


@pytest.mark.parametrize(("verdict", "expected"), [("ALLOW", None), ("REVIEW_REQUIRED", "dec-new")])
def test_reevaluate_required_is_skipped_and_evaluated_afresh(
    mapped_state: Path, fake: FakeCuria, verdict: str, expected: str | None
) -> None:
    script(
        fake,
        [item("d-stale", "2026-12-06T10:00:00Z")],
        {"d-stale": authorization("d-stale", PARAMS, allowed=False, status="REEVALUATE_REQUIRED")},
    )
    evaluate_with(fake, answer("PROTECT", verdict, "dec-new"))
    outcome = decide(call(), mapped_state)
    assert [s for s in fake.sequence() if s in REGISTRY] == REGISTRY
    assert len(fake.calls("POST", "/decision/evaluate")) == 1
    assert outcome.decision_id != "d-stale"
    if expected is None:
        assert outcome == Outcome(decision_id="dec-new")
    else:
        assert outcome.deny is not None and expected in outcome.deny


def test_end_to_end_retry_after_approval_runs_under_it(mapped_state: Path, fake: FakeCuria) -> None:
    evaluate_with(fake, answer("PROTECT", "REVIEW_REQUIRED", "D"))
    first = decide(call(), mapped_state)
    assert first.deny is not None and "D" in first.deny
    script(fake, [item("D", "2026-12-06T10:00:00Z")], {"D": authorization("D", PARAMS)})
    assert decide(call(), mapped_state) == Outcome(decision_id="D")
    assert len(fake.calls("POST", "/decision/evaluate")) == 1


def test_malformed_listing_is_ignored(mapped_state: Path, fake: FakeCuria) -> None:
    fake.routes[("GET", "/decision/continuations")] = Reply(body={"items": ["junk", item("d", "")]})
    fake.routes[("POST", "/decision/authorize")] = Reply(body={"execution_allowed": True})
    evaluate_with(fake, answer("PROTECT", "ALLOW", "dec-fresh"))
    assert decide(call(), mapped_state) == Outcome(decision_id="dec-fresh")
