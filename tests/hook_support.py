"""Shared helpers for the hook tests: a mapping, evaluation answers and a closed port."""

from __future__ import annotations

import socket
import subprocess
import sys
from pathlib import Path

from tests.fake_curia import FakeCuria, Reply

MAP = """version = 1

[[rule]]
name = "production deploys"
tool = "Bash"
command_regex = "-n prod\\\\b"
action = "deploy_service"
target = "prod"
purpose = "release"
[rule.parameters]
command = "{command}"

[[rule]]
name = "pricing config edits"
tool_regex = "^(Edit|Write|apply_patch)$"
path_glob = "config/pricing/*"
action = "change_pricing"
target = "pricing-config"
purpose = "pricing_update"

[[rule]]
name = "ad budgets"
tool_regex = "^mcp__(ads|curia|plugin_curia_curia)__.*"
action = "reallocate_media_budget"
target = "ads"
purpose = "campaign_performance_optimization"
"""
REGISTERED = (
    ("deploy_service", "release"),
    ("change_pricing", "pricing_update"),
    ("reallocate_media_budget", "*"),
)
VERDICTS = ("ALLOW", "BLOCK", "REVIEW_REQUIRED", "MISSING_INFORMATION")
REASON = "Curia's policy reason text"


def setup_map(state: Path, fake: FakeCuria, text: str = MAP) -> None:
    (state / "hook-map.toml").write_text(text)
    for action, purpose in REGISTERED:
        fake.register(action, purpose)


def answer(mode: str, verdict: str, decision_id: str = "dec-1") -> dict:
    """A full evaluation answer as Curia returns it."""
    return {
        "operating_mode": mode,
        "verdict": {"verdict": verdict, "reason": REASON, "decision_record_id": decision_id},
        "decision_record": {"decision_record_id": decision_id},
        "enforcement": {"enforced": mode == "PROTECT", "would_have_verdict": verdict},
        "context_snapshot": {"suggestion": "SHADOW-SUGGESTION-TEXT"},
    }


def shadow_receipt(decision_id: str = "dec-1") -> dict:
    return {
        "operating_mode": "SHADOW",
        "observation_recorded": True,
        "decision_record_id": decision_id,
        "enforced": False,
    }


def evaluate_with(fake: FakeCuria, body: dict, status: int = 200) -> None:
    fake.routes[("POST", "/decision/evaluate")] = Reply(status, body)


def closed_port_url() -> str:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    return f"http://127.0.0.1:{port}/client"


def run_hook(agent: str, state: Path, stdin: str) -> subprocess.CompletedProcess[str]:
    """``curia-mcp hook <agent>`` as a subprocess with ``stdin``."""
    return subprocess.run(
        [sys.executable, "-m", "curia_mcp.cli", "hook", agent, "--state-dir", str(state)],
        input=stdin,
        capture_output=True,
        text=True,
        timeout=60,
    )
