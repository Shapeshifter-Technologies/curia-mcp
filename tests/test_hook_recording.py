"""AH10: PostToolUse execution recording through hook-pending.json, for both agents, against the fake Curia."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import pytest

from curia_mcp import pending
from tests.agent_fixtures import AGENTS, KINDS, fixture
from tests.conftest import sentinel
from tests.fake_curia import FakeCuria, Reply
from tests.hook_support import VERDICTS, answer, closed_port_url, evaluate_with, run_hook, setup_map, shadow_receipt

PENDING = "hook-pending.json"


def entries(state: Path) -> dict:
    path = state / PENDING
    return json.loads(path.read_text()) if path.exists() else {}


def run(agent: str, state: Path, event: dict) -> subprocess.CompletedProcess[str]:
    return run_hook(agent, state, json.dumps(event))


def pre_then_post(agent: str, state: Path, kind: str = "bash-mapped") -> tuple[dict, dict]:
    pre_event, post_event = fixture(agent, "pre", kind), fixture(agent, "post", kind)
    assert run(agent, state, pre_event).returncode == 0
    return pre_event, post_event


@pytest.fixture
def mapped_state(state: Path, fake: FakeCuria) -> Path:
    setup_map(state, fake)
    fake.routes[("POST", "/decision/execution")] = Reply(body={"sequence": 7})
    return state


@pytest.mark.parametrize("agent", AGENTS)
def test_allowed_call_is_remembered_then_recorded_once(mapped_state: Path, fake: FakeCuria, agent: str) -> None:
    evaluate_with(fake, answer("PROTECT", "ALLOW", "dec-a"))
    pre_event, post_event = pre_then_post(agent, mapped_state)
    tool_use_id = pre_event["tool_use_id"]
    stored = entries(mapped_state)
    assert list(stored) == [tool_use_id]
    assert stored[tool_use_id]["decision_record_id"] == "dec-a"
    assert set(stored[tool_use_id]) == {"decision_record_id", "created_at"}
    assert stat.S_IMODE(os.stat(mapped_state / PENDING).st_mode) == 0o600
    done = run(agent, mapped_state, post_event)
    assert (done.returncode, done.stdout) == (0, "")
    (recorded,) = fake.calls("POST", "/decision/execution")
    assert recorded.body == {
        "decision_record_id": "dec-a",
        "status": "EXECUTED",
        "details": {"tool_name": post_event["tool_name"], "tool_use_id": tool_use_id},
    }
    assert entries(mapped_state) == {}
    run(agent, mapped_state, post_event)
    assert len(fake.calls("POST", "/decision/execution")) == 1


@pytest.mark.parametrize("agent", AGENTS)
def test_reused_approval_is_recorded(mapped_state: Path, fake: FakeCuria, agent: str) -> None:
    params = fixture(agent, "pre", "bash-mapped")["tool_input"]["command"]
    fake.routes[("GET", "/decision/continuations")] = Reply(
        body={
            "items": [
                {
                    "decision_record_id": "dec-approved",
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
        body={"execution_allowed": True, "action_request": {"parameters": {"command": params}}}
    )
    _, post_event = pre_then_post(agent, mapped_state)
    run(agent, mapped_state, post_event)
    assert [r.body["decision_record_id"] for r in fake.calls("POST", "/decision/execution")] == ["dec-approved"]


@pytest.mark.parametrize("agent", AGENTS)
@pytest.mark.parametrize("body", [*(answer("SHADOW", v, "dec-s") for v in VERDICTS), shadow_receipt("dec-s")])
def test_shadow_call_that_ran_is_recorded(mapped_state: Path, fake: FakeCuria, agent: str, body: dict) -> None:
    evaluate_with(fake, body)
    _, post_event = pre_then_post(agent, mapped_state)
    run(agent, mapped_state, post_event)
    assert [r.body["decision_record_id"] for r in fake.calls("POST", "/decision/execution")] == ["dec-s"]


@pytest.mark.parametrize("agent", AGENTS)
@pytest.mark.parametrize("verdict", VERDICTS)
def test_recommend_call_that_ran_is_recorded(mapped_state: Path, fake: FakeCuria, agent: str, verdict: str) -> None:
    evaluate_with(fake, answer("RECOMMEND", verdict, "dec-r"))
    _, post_event = pre_then_post(agent, mapped_state)
    run(agent, mapped_state, post_event)
    assert [r.body["decision_record_id"] for r in fake.calls("POST", "/decision/execution")] == ["dec-r"]


@pytest.mark.parametrize("agent", AGENTS)
@pytest.mark.parametrize("verdict", ["REVIEW_REQUIRED", "BLOCK", "MISSING_INFORMATION", "MAPPING_REQUIRED"])
def test_denied_protect_call_is_never_recorded(mapped_state: Path, fake: FakeCuria, agent: str, verdict: str) -> None:
    if verdict == "MAPPING_REQUIRED":
        fake.grants.clear()
    else:
        evaluate_with(fake, answer("PROTECT", verdict, "dec-d"))
    _, post_event = pre_then_post(agent, mapped_state)
    assert entries(mapped_state) == {}
    run(agent, mapped_state, post_event)
    assert fake.calls("POST", "/decision/execution") == []


@pytest.mark.parametrize("agent", AGENTS)
@pytest.mark.parametrize("kind", ["bash-unmapped", "curia-mcp"])
def test_post_without_entry_sends_nothing(mapped_state: Path, fake: FakeCuria, agent: str, kind: str) -> None:
    _, post_event = pre_then_post(agent, mapped_state, kind)
    done = run(agent, mapped_state, post_event)
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")
    assert fake.requests == []


@pytest.mark.parametrize("agent", AGENTS)
@pytest.mark.parametrize(
    "failure", [Reply(404, {"error": "no"}), Reply(409, {"error": "refused"}), Reply(500, {}), "unreachable"]
)
def test_failed_recording_one_stderr_line_exit_0_no_entry(
    mapped_state: Path, fake: FakeCuria, agent: str, failure: object
) -> None:
    evaluate_with(fake, answer("PROTECT", "ALLOW", "dec-a"))
    _, post_event = pre_then_post(agent, mapped_state)
    if failure == "unreachable":
        config = json.loads((mapped_state / "config.json").read_text())
        config["server"] = closed_port_url()
        (mapped_state / "config.json").write_text(json.dumps(config))
    else:
        assert isinstance(failure, Reply)
        fake.routes[("POST", "/decision/execution")] = failure
    done = run(agent, mapped_state, post_event)
    assert done.returncode == 0 and done.stdout == ""
    assert len(done.stderr.strip().splitlines()) == 1 and "dec-a" in done.stderr
    assert entries(mapped_state) == {}


@pytest.mark.parametrize("agent", AGENTS)
def test_expired_entries_are_dropped_by_either_event_and_never_sent(
    mapped_state: Path, fake: FakeCuria, agent: str
) -> None:
    old = (pending.now() - timedelta(hours=25)).isoformat()
    recent = (pending.now() - timedelta(hours=23)).isoformat()
    stale = {"old-call": {"decision_record_id": "dec-old", "created_at": old}}
    keep = {"recent-call": {"decision_record_id": "dec-recent", "created_at": recent}}
    for event_kind in ("pre", "post"):
        (mapped_state / PENDING).write_text(json.dumps({**stale, **keep}))
        run(agent, mapped_state, fixture(agent, event_kind, "bash-unmapped"))
        assert entries(mapped_state) == keep
    run(agent, mapped_state, {**fixture(agent, "post", "bash-unmapped"), "tool_use_id": "old-call"})
    assert fake.calls("POST", "/decision/execution") == []


def test_concurrent_writers_keep_every_entry(tmp_path: Path) -> None:
    code = (
        "import sys\nfrom pathlib import Path\nfrom curia_mcp import pending\n"
        "for i in range(20):\n    pending.remember(Path(sys.argv[1]), f'{sys.argv[2]}-{i}', 'dec')\n"
    )
    writers = [subprocess.Popen([sys.executable, "-c", code, str(tmp_path), f"writer{n}"]) for n in range(6)]
    assert all(writer.wait() == 0 for writer in writers)
    assert len(entries(tmp_path)) == 6 * 20


@pytest.mark.parametrize("agent", AGENTS)
@pytest.mark.parametrize("kind", KINDS)
def test_outcome_is_never_sent(mapped_state: Path, fake: FakeCuria, agent: str, kind: str) -> None:
    evaluate_with(fake, answer("PROTECT", "ALLOW"))
    _, post_event = pre_then_post(agent, mapped_state, kind)
    run(agent, mapped_state, post_event)
    assert fake.calls("POST", "/decision/outcome") == []


@pytest.mark.parametrize("agent", AGENTS)
def test_no_tool_input_or_output_reaches_curia_or_the_file(mapped_state: Path, fake: FakeCuria, agent: str) -> None:
    secret_in, secret_out = sentinel("input"), sentinel("output")
    (mapped_state / "hook-map.toml").write_text(
        'version = 1\n[[rule]]\ntool = "Bash"\naction = "deploy_service"\ntarget = "prod"\npurpose = "release"\n'
    )
    evaluate_with(fake, answer("PROTECT", "ALLOW", "dec-a"))
    pre_event = fixture(agent, "pre", "bash-mapped")
    pre_event["tool_input"] = {**pre_event["tool_input"], "command": f"echo {secret_in}"}
    post_event = {**fixture(agent, "post", "bash-mapped"), "tool_input": pre_event["tool_input"]}
    post_event["tool_response"] = {"stdout": secret_out}
    run(agent, mapped_state, pre_event)
    assert secret_in not in (mapped_state / PENDING).read_text()
    run(agent, mapped_state, post_event)
    for request in fake.requests:
        assert secret_in not in request.raw and secret_out not in request.raw
    assert len(fake.calls("POST", "/decision/execution")) == 1


def test_unwritable_state_does_not_block_the_call(mapped_state: Path, fake: FakeCuria) -> None:
    evaluate_with(fake, answer("PROTECT", "ALLOW", "dec-a"))
    (mapped_state / pending.LOCKNAME).mkdir()  # the lock file cannot be opened
    done = run("claude", mapped_state, fixture("claude", "pre", "bash-mapped"))
    assert (done.returncode, done.stdout) == (0, "")
    assert "could not update hook-pending.json" in done.stderr
    post = run("claude", mapped_state, {**fixture("claude", "post", "bash-mapped")})
    assert post.returncode == 0


def test_post_without_tool_use_id_prunes_only(mapped_state: Path, fake: FakeCuria) -> None:
    event = fixture("codex", "post", "bash-mapped")
    del event["tool_use_id"]
    assert run("codex", mapped_state, event).returncode == 0
    assert fake.requests == []


def test_malformed_pending_entries_are_dropped(tmp_path: Path) -> None:
    (tmp_path / PENDING).write_text(
        json.dumps({"a": "junk", "b": {"decision_record_id": "d", "created_at": "not a date"}, "c": {"x": 1}})
    )
    assert pending.take(tmp_path, "b") is None
    assert entries(tmp_path) == {}
    (tmp_path / PENDING).write_text("[]")
    pending.prune(tmp_path)
    assert entries(tmp_path) == {}
