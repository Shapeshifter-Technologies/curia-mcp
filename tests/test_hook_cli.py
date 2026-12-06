"""AH8: ``curia-mcp hook claude|codex`` as a subprocess, every fixture through every row of spec §2.3's table."""

from __future__ import annotations

import json
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from curia_mcp.client import write_config
from tests.agent_fixtures import AGENTS, KINDS, fixture
from tests.fake_curia import FakeCuria, Reply
from tests.hook_support import MAP, REASON, answer, closed_port_url, evaluate_with, setup_map, shadow_receipt

MAPPED_KINDS = ("bash-mapped", "edit-mapped", "other-mcp")


def run_hook(agent: str, state: Path, stdin: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "curia_mcp.cli", "hook", agent, "--state-dir", str(state)],
        input=stdin,
        capture_output=True,
        text=True,
        timeout=60,
    )


def deny_reason(agent: str, stdout: str) -> str:
    """The deny reason of a hook's stdout, asserting the agent's native shape."""
    document = json.loads(stdout)
    assert list(document) == ["hookSpecificOutput"]
    output = document["hookSpecificOutput"]
    assert output["hookEventName"] == "PreToolUse"
    assert output["permissionDecision"] == "deny"
    assert set(output) == {"hookEventName", "permissionDecision", "permissionDecisionReason"}
    return output["permissionDecisionReason"]


# Each row prepares the state directory and the fake, and names the expected result for a mapped call:
# None (no output), ("deny", words in the reason) or ("context", the Recommend line, for Claude only).
Row = Callable[[Path, FakeCuria], None]


def _evaluate(body: dict, status: int = 200) -> Row:
    def prepare(_state: Path, fake: FakeCuria) -> None:
        evaluate_with(fake, body, status)

    return prepare


def _unreachable(state: Path, _fake: FakeCuria) -> None:
    write_config(state, closed_port_url(), "token")


def _not_linked(state: Path, _fake: FakeCuria) -> None:
    (state / "config.json").unlink()


def _signed_out(_state: Path, fake: FakeCuria) -> None:
    fake.routes[("GET", "/decision/continuations")] = Reply(401, {})
    fake.routes[("GET", "/auth/me")] = Reply(401, {})


def _unregistered(_state: Path, fake: FakeCuria) -> None:
    fake.grants.clear()


def _template_missing(state: Path, fake: FakeCuria) -> None:
    (state / "hook-map.toml").write_text(MAP.replace('target = "prod"', 'target = "{namespace}"'))
    evaluate_with(fake, answer("PROTECT", "ALLOW"))  # the other rules still evaluate


def _reevaluate(_state: Path, fake: FakeCuria) -> None:
    fake.routes[("GET", "/decision/continuations")] = Reply(
        body={
            "items": [
                {
                    "decision_record_id": "dec-old",
                    "action": "deploy_service",
                    "target": "prod",
                    "purpose": "release",
                    "state": "APPROVED_RECHECK_REQUIRED",
                    "created_at": "2026-12-06T10:00:00Z",
                }
            ]
        }
    )
    fake.routes[("POST", "/decision/authorize")] = Reply(
        body={
            "decision_record_id": "dec-old",
            "execution_allowed": False,
            "status": "REEVALUATE_REQUIRED",
            "reason": "settings changed",
            "action_request": {"parameters": {"command": "kubectl apply -f deploy.yaml -n prod"}},
        }
    )
    evaluate_with(fake, answer("PROTECT", "REVIEW_REQUIRED", "dec-new"))


ROWS: dict[str, tuple[Row, object]] = {
    "shadow-full": (_evaluate(answer("SHADOW", "BLOCK")), None),
    "shadow-receipt": (_evaluate(shadow_receipt()), None),
    "protect-allow": (_evaluate(answer("PROTECT", "ALLOW")), None),
    "protect-review": (_evaluate(answer("PROTECT", "REVIEW_REQUIRED", "dec-rv")), ("deny", ["dec-rv", "retry"])),
    "protect-block": (_evaluate(answer("PROTECT", "BLOCK", "dec-bl")), ("deny", ["BLOCK", REASON, "dec-bl"])),
    "protect-missing": (
        _evaluate(answer("PROTECT", "MISSING_INFORMATION", "dec-mi")),
        ("deny", ["MISSING_INFORMATION", REASON]),
    ),
    "reevaluate-required": (_reevaluate, ("deny", ["dec-new"])),
    "mapping-required": (_unregistered, ("deny", ["MAPPING_REQUIRED"])),
    "unreachable": (_unreachable, ("deny", ["unreachable"])),
    "not-linked": (_not_linked, ("deny", ["not linked"])),
    "signed-out": (_signed_out, ("deny", ["signed out"])),
    "server-5xx": (_evaluate({"error": "boom"}, 502), ("deny", ["server error (HTTP 502)"])),
    "template-missing": (_template_missing, ("deny", ["namespace"])),
    "recommend": (
        _evaluate(answer("RECOMMEND", "BLOCK", "dec-rc")),
        ("context", f"Curia (Recommend): BLOCK for decision dec-rc: {REASON}"),
    ),
}


def _expected_for(kind: str, row: str, expected: object) -> object:
    if kind not in MAPPED_KINDS:
        return None  # unmapped calls and Curia's own tools never get a decision
    if row == "template-missing" and kind != "bash-mapped":
        return None  # the template rule is the Bash rule; the others are allowed
    return expected


@pytest.mark.parametrize("agent", AGENTS)
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("row", sorted(ROWS))
def test_every_fixture_through_every_row(
    state: Path, fake: FakeCuria, token: str, agent: str, kind: str, row: str
) -> None:
    setup_map(state, fake)
    prepare, expected = ROWS[row]
    prepare(state, fake)
    done = run_hook(agent, state, json.dumps(fixture(agent, "pre", kind)))
    assert done.returncode == 0, done.stderr
    assert 'permissionDecision": "allow' not in done.stdout and '"ask"' not in done.stdout
    assert token not in done.stdout + done.stderr
    want = _expected_for(kind, row, expected)
    if want is None or (isinstance(want, tuple) and want[0] == "context" and agent == "codex"):
        assert done.stdout == ""
        return
    assert isinstance(want, tuple)
    if want[0] == "context":
        assert json.loads(done.stdout) == {
            "hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": want[1]}
        }
        return
    reason = deny_reason(agent, done.stdout)
    for words in want[1]:
        assert words in reason


@pytest.mark.parametrize("agent", AGENTS)
def test_shadow_never_writes_context_or_verdict(state: Path, fake: FakeCuria, agent: str) -> None:
    setup_map(state, fake)
    evaluate_with(fake, answer("SHADOW", "BLOCK"))
    done = run_hook(agent, state, json.dumps(fixture(agent, "pre", "bash-mapped")))
    assert done.returncode == 0
    assert done.stdout == "" and done.stderr == ""


@pytest.mark.parametrize("agent", AGENTS)
def test_invalid_map_denies_both_agents(state: Path, fake: FakeCuria, agent: str) -> None:
    (state / "hook-map.toml").write_text("version = 3\n")
    for kind in KINDS:
        done = run_hook(agent, state, json.dumps(fixture(agent, "pre", kind)))
        assert done.returncode == 0
        if kind == "curia-mcp":
            assert done.stdout == ""
        else:
            reason = deny_reason(agent, done.stdout)
            assert str(state / "hook-map.toml") in reason and "version must be 1" in reason
    assert fake.requests == []


@pytest.mark.parametrize("agent", AGENTS)
@pytest.mark.parametrize("stdin", ["not json", "[]", '{"tool_input": {}}', '{"tool_name": 3}'])
def test_malformed_input_one_stderr_line_exit_1(state: Path, agent: str, stdin: str) -> None:
    done = run_hook(agent, state, stdin)
    assert done.returncode == 1
    assert done.stdout == ""
    assert len(done.stderr.strip().splitlines()) == 1


@pytest.mark.parametrize("agent", AGENTS)
def test_other_events_are_ignored(state: Path, fake: FakeCuria, agent: str) -> None:
    setup_map(state, fake)
    event = {**fixture(agent, "pre", "bash-mapped"), "hook_event_name": "SessionStart"}
    done = run_hook(agent, state, json.dumps(event))
    assert (done.returncode, done.stdout) == (0, "")
    assert fake.requests == []


@pytest.mark.parametrize("agent", AGENTS)
def test_unhandled_error_exits_nonzero(state: Path, agent: str) -> None:
    code = (
        "import sys\nfrom curia_mcp import cli, hook\n"
        "def boom(*_a):\n    raise RuntimeError('forced')\n"
        "hook.decide = boom\nsys.exit(cli.main(sys.argv[1:]))\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", code, "hook", agent, "--state-dir", str(state)],
        input=json.dumps(fixture(agent, "pre", "bash-mapped")),
        capture_output=True,
        text=True,
    )
    assert done.returncode != 0
    assert done.stdout == ""


@pytest.mark.parametrize("agent", AGENTS)
def test_killed_hook_exits_nonzero(state: Path, fake: FakeCuria, agent: str) -> None:
    setup_map(state, fake)
    fake.routes[("GET", "/decision/continuations")] = Reply(delay=5)
    fake.routes[("GET", "/auth/me")] = Reply(delay=5)
    process = subprocess.Popen(
        [sys.executable, "-m", "curia_mcp.cli", "hook", agent, "--state-dir", str(state)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    assert process.stdin is not None
    process.stdin.write(json.dumps(fixture(agent, "pre", "bash-mapped")))
    process.stdin.close()
    time.sleep(0.5)
    process.kill()
    assert process.wait() != 0
