"""AH4: the MCP server's nine tools against the fake Curia (stdio for the tool list, in-process for the rest)."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import anyio
import pytest
from mcp import Client
from mcp.client.stdio import StdioServerParameters
from mcp_types import TextContent

from curia_mcp import server as server_module
from curia_mcp.client import NOT_LINKED, SIGNED_OUT
from curia_mcp.server import build_server
from tests.fake_curia import FakeCuria, Reply

PACKAGE = Path(__file__).resolve().parent.parent / "src" / "curia_mcp"
TOOLS = [
    "ask_curia",
    "list_governed_actions",
    "get_action_context",
    "check_action",
    "list_action_continuations",
    "authorize_execution",
    "wait_for_action_approval",
    "record_execution",
    "record_outcome",
]
FULL_SHADOW = {
    "operating_mode": "SHADOW",
    "verdict": {"verdict": "BLOCK", "reason": "secret policy text", "decision_record_id": "dec-s"},
    "decision_record": {"decision_record_id": "dec-s"},
    "enforcement": {"enforced": False, "would_have_verdict": "BLOCK"},
    "context_snapshot": {"controls": ["c1"]},
}


def call(state: Path, name: str, arguments: dict[str, Any]) -> tuple[bool, Any]:
    """Call one tool in-process; returns (is_error, decoded result or error text)."""

    async def go() -> tuple[bool, Any]:
        async with Client(build_server(state)) as client:
            result = await client.call_tool(name, arguments)
        block = result.content[0]
        assert isinstance(block, TextContent)
        text = block.text
        return result.is_error, text if result.is_error else json.loads(text)

    return anyio.run(go)


def test_stdio_server_lists_exactly_the_nine_tools(state: Path) -> None:
    params = StdioServerParameters(command=sys.executable, args=["-m", "curia_mcp.cli", "--state-dir", str(state)])

    async def go() -> list[str]:
        async with Client(params) as client:
            return [tool.name for tool in (await client.list_tools()).tools]

    assert sorted(anyio.run(go)) == sorted(TOOLS)


@pytest.mark.parametrize(
    "word",
    [
        "execute_mock_budget_shift",
        "prepare_mock_budget_parameters",
        "_harden_demo_authorization",
        "CURIA_DEMO_MOCK_URL",
        "business_precondition",
        "streamable-http",
    ],
)
def test_no_demo_pieces_in_the_package(word: str) -> None:
    for path in PACKAGE.rglob("*"):
        if path.is_file() and path.suffix in {".py", ".json", ".toml", ".md", ".txt"}:
            assert word not in path.read_text(), path


def test_check_action_unregistered_action_is_mapping_required(state: Path, fake: FakeCuria) -> None:
    fake.register("deploy_service", "release")
    error, answer = call(state, "check_action", {"actor": "a", "action": "guess", "target": "t", "purpose": "release"})
    assert not error
    assert answer["status"] == "MAPPING_REQUIRED"
    assert answer["decision_record_id"] is None
    assert answer["requested_action"] == "guess"
    assert answer["registered_actions"] == ["deploy_service"]
    assert fake.calls("POST", "/decision/evaluate") == []


def test_check_action_unregistered_purpose_is_mapping_required(state: Path, fake: FakeCuria) -> None:
    fake.register("deploy_service", "release")
    args = {"actor": "a", "action": "deploy_service", "target": "t", "purpose": "fun"}
    error, answer = call(state, "check_action", args)
    assert not error
    assert answer["status"] == "MAPPING_REQUIRED"
    assert answer["decision_record_id"] is None
    assert answer["requested_purpose"] == "fun"
    assert answer["registered_purposes"] == ["release"]
    assert fake.calls("POST", "/decision/evaluate") == []


def test_check_action_registered_posts_unchanged_and_returns_answer(state: Path, fake: FakeCuria) -> None:
    fake.register("deploy_service", "*")
    answer_body = {"operating_mode": "PROTECT", "verdict": {"verdict": "ALLOW", "reason": "ok"}, "x": 1}
    fake.routes[("POST", "/decision/evaluate")] = Reply(body=answer_body)
    params = {"command": "kubectl apply", "n": 3, "nested": {"a": [1, 2]}}
    args = {"actor": "agent-user", "action": "deploy_service", "target": "prod", "purpose": "release"}
    error, answer = call(state, "check_action", {**args, "parameters": params})
    assert not error
    assert answer == answer_body
    (request,) = fake.calls("POST", "/decision/evaluate")
    assert request.body["action"] == "deploy_service"
    assert request.body["target"] == "prod"
    assert request.body["purpose"] == "release"
    assert request.body["parameters"] == params
    assert fake.sequence()[:4] == ["GET /auth/me", "GET /governance", "GET /authority", "GET /agent-registry"]


def test_check_action_shadow_is_reduced_to_receipt(state: Path, fake: FakeCuria) -> None:
    fake.register("deploy_service")
    fake.routes[("POST", "/decision/evaluate")] = Reply(body=FULL_SHADOW)
    args = {"actor": "a", "action": "deploy_service", "target": "t", "purpose": "p"}
    error, answer = call(state, "check_action", args)
    assert not error
    assert answer == {
        "operating_mode": "SHADOW",
        "observation_recorded": True,
        "decision_record_id": "dec-s",
        "enforced": False,
    }


def test_authorize_execution_shadow_and_others(state: Path, fake: FakeCuria) -> None:
    shadow = {"operating_mode": "SHADOW", "enforced": False, "decision_record_id": "d1", "execution_allowed": True}
    fake.routes[("POST", "/decision/authorize")] = Reply(body={**shadow, "verdict": "BLOCK", "reason": "hidden"})
    error, answer = call(state, "authorize_execution", {"decision_record_id": "d1"})
    assert not error
    assert answer == {
        "operating_mode": "SHADOW",
        "decision_record_id": "d1",
        "execution_allowed": True,
        "observation_only": True,
        "enforced": False,
    }
    protect = {"operating_mode": "PROTECT", "enforced": True, "execution_allowed": False, "verdict": "BLOCK"}
    fake.routes[("POST", "/decision/authorize")] = Reply(body=protect)
    assert call(state, "authorize_execution", {"decision_record_id": "d1"}) == (False, protect)


def test_wait_polls_until_allowed_without_next_tool(
    state: Path, fake: FakeCuria, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(server_module, "SLEEP", lambda _s: None)
    pending = {"operating_mode": "PROTECT", "verdict": "REVIEW_REQUIRED", "status": "REVIEW_PENDING"}
    allowed = {
        "operating_mode": "PROTECT",
        "verdict": "REVIEW_REQUIRED",
        "status": "APPROVED",
        "execution_allowed": True,
    }
    fake.routes[("POST", "/decision/authorize")] = [Reply(body=pending), Reply(body=pending), Reply(body=allowed)]
    error, answer = call(state, "wait_for_action_approval", {"decision_record_id": "d1", "timeout_seconds": 60})
    assert not error
    assert answer["execution_allowed"] is True
    assert answer["continuation"] == "AGENT_MUST_EXECUTE"
    assert "next_tool" not in answer
    assert len(fake.calls("POST", "/decision/authorize")) == 3


def test_wait_stops_on_a_non_review_state(state: Path, fake: FakeCuria) -> None:
    denied = {"operating_mode": "PROTECT", "verdict": "REVIEW_REQUIRED", "status": "REVIEW_DENIED"}
    fake.routes[("POST", "/decision/authorize")] = Reply(body=denied)
    error, answer = call(state, "wait_for_action_approval", {"decision_record_id": "d1", "timeout_seconds": 60})
    assert not error
    assert answer["continuation"] == "NOT_AUTHORIZED"
    assert "next_tool" not in answer
    assert len(fake.calls("POST", "/decision/authorize")) == 1


def test_wait_times_out(state: Path, fake: FakeCuria) -> None:
    pending = {"operating_mode": "PROTECT", "verdict": "REVIEW_REQUIRED", "status": "REVIEW_PENDING"}
    fake.routes[("POST", "/decision/authorize")] = Reply(body=pending)
    error, answer = call(state, "wait_for_action_approval", {"decision_record_id": "d1", "timeout_seconds": 0})
    assert not error
    assert answer["continuation"] == "AWAITING_AGENT_CONTINUATION"
    assert "next_tool" not in answer


@pytest.mark.parametrize("timeout", [-1, 121])
def test_wait_rejects_out_of_range_timeout(state: Path, fake: FakeCuria, timeout: int) -> None:
    error, text = call(state, "wait_for_action_approval", {"decision_record_id": "d1", "timeout_seconds": timeout})
    assert error
    assert "between 0 and 120" in text
    assert fake.calls("POST", "/decision/authorize") == []


def test_get_action_context_passes_and_redacts_shadow(state: Path, fake: FakeCuria) -> None:
    context = {"operating_mode": "PROTECT", "controls": [{"id": "c"}], "execution_allowed": False}
    fake.routes[("GET", "/decision/action-context")] = Reply(body=context)
    args = {"action": "deploy_service", "target": "prod", "purpose": "release"}
    assert call(state, "get_action_context", args) == (False, context)
    (request,) = fake.calls("GET", "/decision/action-context")
    assert request.query == {"action": ["deploy_service"], "target": ["prod"], "purpose": ["release"]}
    fake.routes[("GET", "/decision/action-context")] = Reply(body={**context, "operating_mode": "SHADOW"})
    assert call(state, "get_action_context", args) == (
        False,
        {"operating_mode": "SHADOW", "observation_only": True, "authorization": "NOT_EVALUATED"},
    )


def test_tool_not_linked(tmp_path: Path, fake: FakeCuria) -> None:
    error, text = call(tmp_path / "empty", "list_governed_actions", {})
    assert error
    assert text.endswith(NOT_LINKED)
    assert fake.requests == []


def test_tool_signed_out(state: Path, fake: FakeCuria) -> None:
    fake.routes[("GET", "/decision/continuations")] = Reply(401, {"error": "expired"})
    error, text = call(state, "list_action_continuations", {"limit": 5})
    assert error
    assert text.endswith(SIGNED_OUT)


def test_5xx_body_does_not_reach_the_caller(state: Path, fake: FakeCuria) -> None:
    fake.routes[("POST", "/ask")] = Reply(500, {"error": "Traceback SECRET-INTERNAL-DETAIL"})
    error, text = call(state, "ask_curia", {"question": "q"})
    assert error
    assert "SECRET-INTERNAL-DETAIL" not in text
    assert "500" not in text


def test_4xx_detail_is_shown(state: Path, fake: FakeCuria) -> None:
    fake.routes[("POST", "/decision/execution")] = Reply(409, {"error": "execution requires approval"})
    error, text = call(state, "record_execution", {"decision_record_id": "d", "status": "EXECUTED"})
    assert error
    assert "Curia server HTTP 409:" in text and "execution requires approval" in text


def test_simple_tools_send_their_requests(state: Path, fake: FakeCuria) -> None:
    fake.routes[("POST", "/ask")] = Reply(body={"answer": "a"})
    fake.routes[("POST", "/decision/execution")] = Reply(body={"sequence": 1})
    fake.routes[("POST", "/decision/outcome")] = Reply(body={"sequence": 2})
    fake.register("deploy_service", "release")
    assert call(state, "ask_curia", {"question": "why?"}) == (False, {"answer": "a"})
    assert fake.calls("POST", "/ask")[0].body == {"question": "why?", "budget": 400, "record": True}
    record = {"decision_record_id": "d", "status": "EXECUTED", "details": {"k": "v"}}
    assert call(state, "record_execution", record) == (False, {"sequence": 1})
    assert fake.calls("POST", "/decision/execution")[0].body == record
    assert call(state, "record_outcome", {"decision_record_id": "d", "status": "ok"}) == (False, {"sequence": 2})
    assert fake.calls("POST", "/decision/outcome")[0].body == {"decision_record_id": "d", "status": "ok", "details": {}}
    error, listed = call(state, "list_governed_actions", {})
    assert not error
    assert [a["action"] for a in listed["actions"]] == ["deploy_service"]
    assert listed["authenticated_actor"] == "agent-user"
    assert call(state, "list_action_continuations", {"limit": 7})[0] is False
    assert fake.calls("GET", "/decision/continuations")[0].query == {"limit": ["7"]}
    assert call(state, "list_action_continuations", {"limit": 0})[0] is True
