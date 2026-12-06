"""AH7 (and AH6's D31 denies): the agent-neutral PreToolUse outcome against the fake Curia."""

from __future__ import annotations

from pathlib import Path

import pytest

from curia_mcp import hook
from curia_mcp.client import write_config
from curia_mcp.hook import Outcome, decide
from tests.agent_fixtures import AGENTS, fixture
from tests.fake_curia import FakeCuria, Reply
from tests.hook_support import REASON, VERDICTS, answer, closed_port_url, evaluate_with, setup_map, shadow_receipt

REGISTRY = ["GET /auth/me", "GET /governance", "GET /authority", "GET /agent-registry"]


@pytest.fixture
def mapped_state(state: Path, fake: FakeCuria) -> Path:
    setup_map(state, fake)
    return state


def pre(agent: str, kind: str) -> dict:
    return fixture(agent, "pre", kind)


def requests_after_reuse(fake: FakeCuria) -> list[str]:
    return [s for s in fake.sequence() if not s.startswith(("GET /decision/continuations", "POST /decision/authorize"))]


@pytest.mark.parametrize("agent", AGENTS)
def test_unmapped_call_no_decision_no_request(mapped_state: Path, fake: FakeCuria, agent: str) -> None:
    assert decide(pre(agent, "bash-unmapped"), mapped_state) == Outcome()
    assert fake.requests == []


@pytest.mark.parametrize("name", ["mcp__curia__check_action", "mcp__plugin_curia_curia__list_governed_actions"])
def test_curia_own_tools_pass_even_when_a_rule_matches(mapped_state: Path, fake: FakeCuria, name: str) -> None:
    event = {**pre("claude", "curia-mcp"), "tool_name": name}
    assert decide(event, mapped_state) == Outcome()
    assert decide(pre("codex", "curia-mcp"), mapped_state) == Outcome()
    assert fake.requests == []


@pytest.mark.parametrize("agent", AGENTS)
def test_mapped_call_request_order_and_body(mapped_state: Path, fake: FakeCuria, agent: str) -> None:
    evaluate_with(fake, answer("PROTECT", "ALLOW"))
    decide(pre(agent, "bash-mapped"), mapped_state)
    assert requests_after_reuse(fake) == [*REGISTRY, "POST /decision/evaluate"]
    (evaluation,) = fake.calls("POST", "/decision/evaluate")
    assert evaluation.body == {
        "action": "deploy_service",
        "target": "prod",
        "purpose": "release",
        "parameters": {"command": "kubectl apply -f deploy.yaml -n prod"},
    }


def test_locally_unregistered_action_or_purpose_is_denied_without_evaluation(state: Path, fake: FakeCuria) -> None:
    setup_map(state, fake)
    fake.grants.clear()
    fake.register("change_pricing", "other_purpose")
    outcome = decide(pre("claude", "bash-mapped"), state)
    assert outcome.deny is not None and "MAPPING_REQUIRED" in outcome.deny and '"deploy_service"' in outcome.deny
    purpose = decide(pre("claude", "edit-mapped"), state)
    assert purpose.deny is not None and "MAPPING_REQUIRED" in purpose.deny and '"pricing_update"' in purpose.deny
    assert fake.calls("POST", "/decision/evaluate") == []


def test_server_mapping_required_is_denied(mapped_state: Path, fake: FakeCuria) -> None:
    server = {
        "status": "MAPPING_REQUIRED",
        "execution_allowed": False,
        "decision_record_id": None,
        "requested_action": "deploy_service",
        "registered_actions": [],
        "reason": "Unrecognized business action.",
    }
    evaluate_with(fake, server)
    outcome = decide(pre("codex", "bash-mapped"), mapped_state)
    assert outcome.deny is not None and "MAPPING_REQUIRED" in outcome.deny and '"deploy_service"' in outcome.deny
    assert outcome.decision_id is None


def test_protect_allow_no_decision_remembers_id(mapped_state: Path, fake: FakeCuria) -> None:
    evaluate_with(fake, answer("PROTECT", "ALLOW", "dec-allow"))
    assert decide(pre("claude", "bash-mapped"), mapped_state) == Outcome(decision_id="dec-allow")


@pytest.mark.parametrize("body", [*(answer("SHADOW", v, "dec-s") for v in VERDICTS), shadow_receipt("dec-s")])
def test_shadow_no_decision_remembers_id_and_reveals_nothing(
    mapped_state: Path, fake: FakeCuria, body: dict, capfd: pytest.CaptureFixture[str]
) -> None:
    evaluate_with(fake, body)
    assert decide(pre("claude", "bash-mapped"), mapped_state) == Outcome(decision_id="dec-s")
    out, err = capfd.readouterr()
    assert out == err == ""


def test_protect_review_required_deny_text(mapped_state: Path, fake: FakeCuria) -> None:
    evaluate_with(fake, answer("PROTECT", "REVIEW_REQUIRED", "dec-review"))
    outcome = decide(pre("claude", "bash-mapped"), mapped_state)
    assert outcome.deny is not None and outcome.decision_id is None
    for words in ("dec-review", "approve it in the Curia console", "retry the same call", "wait_for_action_approval"):
        assert words in outcome.deny


@pytest.mark.parametrize("verdict", ["BLOCK", "MISSING_INFORMATION"])
def test_protect_block_and_missing_information_deny_with_reason(
    mapped_state: Path, fake: FakeCuria, verdict: str
) -> None:
    evaluate_with(fake, answer("PROTECT", verdict, "dec-b"))
    outcome = decide(pre("codex", "bash-mapped"), mapped_state)
    assert outcome.deny is not None and REASON in outcome.deny and "dec-b" in outcome.deny and verdict in outcome.deny


def test_unexpected_protect_answer_is_denied(mapped_state: Path, fake: FakeCuria) -> None:
    evaluate_with(fake, {"operating_mode": "PROTECT", "verdict": {"verdict": "MAYBE"}})
    outcome = decide(pre("claude", "bash-mapped"), mapped_state)
    assert outcome.deny is not None and "unexpected answer" in outcome.deny


@pytest.mark.parametrize("verdict", VERDICTS)
def test_recommend_no_decision_with_context_line(mapped_state: Path, fake: FakeCuria, verdict: str) -> None:
    evaluate_with(fake, answer("RECOMMEND", verdict, "dec-r"))
    outcome = decide(pre("claude", "bash-mapped"), mapped_state)
    assert outcome == Outcome(decision_id="dec-r", context=f"Curia (Recommend): {verdict} for decision dec-r: {REASON}")


def test_unreachable_connection_refused(tmp_path: Path, fake: FakeCuria, token: str) -> None:
    write_config(tmp_path, closed_port_url(), token)
    setup_map(tmp_path, fake)
    outcome = decide(pre("claude", "bash-mapped"), tmp_path)
    assert outcome.deny is not None and "unreachable" in outcome.deny
    assert decide(pre("claude", "bash-unmapped"), tmp_path) == Outcome()


def test_unreachable_no_answer_within_timeout(
    mapped_state: Path, fake: FakeCuria, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert hook.REQUEST_TIMEOUT == 15.0
    monkeypatch.setattr(hook, "REQUEST_TIMEOUT", 0.2)
    fake.routes[("GET", "/decision/continuations")] = Reply(delay=1.0)
    fake.routes[("GET", "/auth/me")] = Reply(delay=1.0)
    outcome = decide(pre("codex", "bash-mapped"), mapped_state)
    assert outcome.deny is not None and "unreachable" in outcome.deny


def test_not_linked(tmp_path: Path, fake: FakeCuria) -> None:
    setup_map(tmp_path, fake)
    outcome = decide(pre("claude", "bash-mapped"), tmp_path)
    assert outcome.deny is not None and "not linked" in outcome.deny
    assert fake.requests == []


def test_signed_out(mapped_state: Path, fake: FakeCuria) -> None:
    fake.routes[("GET", "/decision/continuations")] = Reply(401, {})
    fake.routes[("GET", "/auth/me")] = Reply(401, {})
    outcome = decide(pre("claude", "bash-mapped"), mapped_state)
    assert outcome.deny is not None and "signed out" in outcome.deny


@pytest.mark.parametrize(("status", "words"), [(500, "server error (HTTP 500)"), (503, "server error (HTTP 503)")])
def test_5xx_is_denied_naming_it(mapped_state: Path, fake: FakeCuria, status: int, words: str) -> None:
    evaluate_with(fake, {"error": "internal detail"}, status)
    outcome = decide(pre("claude", "bash-mapped"), mapped_state)
    assert outcome.deny is not None and words in outcome.deny and "internal detail" not in outcome.deny


@pytest.mark.parametrize("status", [400, 403, 404, 409])
def test_other_4xx_is_denied_naming_status(mapped_state: Path, fake: FakeCuria, status: int) -> None:
    evaluate_with(fake, {"error": "x"}, status)
    outcome = decide(pre("codex", "bash-mapped"), mapped_state)
    assert outcome.deny is not None and f"HTTP {status}" in outcome.deny


def test_bad_server_url_in_config_is_denied(tmp_path: Path, fake: FakeCuria) -> None:
    (tmp_path / "config.json").write_text('{"server": "file:///etc", "client_session": "t"}')
    setup_map(tmp_path, fake)
    outcome = decide(pre("claude", "bash-mapped"), tmp_path)
    assert outcome.deny is not None and "http or https" in outcome.deny


# --- D31: mapping errors (AH6) ------------------------------------------------------------------------------------


@pytest.mark.parametrize("agent", AGENTS)
def test_invalid_map_denies_every_call_but_curia_tools(state: Path, fake: FakeCuria, agent: str) -> None:
    (state / "hook-map.toml").write_text('version = 2\n[[rule]]\ntool = "x"\n')
    path = str(state / "hook-map.toml")
    for kind in ("bash-unmapped", "bash-mapped", "edit-mapped", "other-mcp"):
        outcome = decide(pre(agent, kind), state)
        assert outcome.deny is not None and path in outcome.deny and "version must be 1" in outcome.deny
    assert decide(pre(agent, "curia-mcp"), state) == Outcome()
    assert fake.requests == []


def test_unreadable_map_denies(state: Path, fake: FakeCuria) -> None:
    path = state / "hook-map.toml"
    path.write_text("version = 1\n")
    path.chmod(0o000)
    try:
        outcome = decide(pre("codex", "bash-unmapped"), state)
    finally:
        path.chmod(0o600)
    assert outcome.deny is not None and str(path) in outcome.deny and "cannot read" in outcome.deny
    assert fake.requests == []


def test_missing_template_field_denies_that_call_only(mapped_state: Path, fake: FakeCuria) -> None:
    (mapped_state / "hook-map.toml").write_text(
        'version = 1\n[[rule]]\nname = "ns deploys"\ntool = "Bash"\naction = "deploy_service"\n'
        'target = "{namespace}"\npurpose = "release"\n'
    )
    event = pre("claude", "bash-mapped")
    outcome = decide(event, mapped_state)
    assert outcome.deny is not None and '"ns deploys"' in outcome.deny and "namespace" in outcome.deny
    assert fake.requests == []
    evaluate_with(fake, answer("PROTECT", "ALLOW"))
    with_field = {**event, "tool_input": {**event["tool_input"], "namespace": "prod"}}
    assert decide(with_field, mapped_state) == Outcome(decision_id="dec-1")
    assert fake.calls("POST", "/decision/evaluate")[0].body["target"] == "prod"


def test_no_outcome_contains_the_client_session(mapped_state: Path, fake: FakeCuria, token: str) -> None:
    cases = [
        (("POST", "/decision/evaluate"), Reply(body=answer("PROTECT", "REVIEW_REQUIRED"))),
        (("POST", "/decision/evaluate"), Reply(body=answer("PROTECT", "BLOCK"))),
        (("POST", "/decision/evaluate"), Reply(body=answer("RECOMMEND", "BLOCK"))),
        (("POST", "/decision/evaluate"), Reply(500, {"echo": token})),
        (("POST", "/decision/evaluate"), Reply(404, {"echo": token})),
        (("GET", "/auth/me"), Reply(401, {})),
    ]
    for route, reply in cases:
        fake.routes[route] = reply
        outcome = decide(pre("claude", "bash-mapped"), mapped_state)
        assert token not in f"{outcome.deny}{outcome.context}"
