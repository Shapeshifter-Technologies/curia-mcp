#!/usr/bin/env python3
"""A standalone fake Curia for verifying curia-mcp by hand or by an agent. Never a real Curia.

Usage (from the repository root, with the project's .venv):

    .venv/bin/python skills/verify-curia-mcp/scripts/fake_curia.py --scenario <scenario.json> \
        --log <requests.jsonl> --url-file <url.txt>

It serves on 127.0.0.1 at a free port, writes its base URL (".../client") to --url-file once ready, appends one JSON
line per request to --log (method, path, query, body; never headers), and runs until it is killed. It answers:

- the link flow (/link/start, then /link/poll approves at once with a synthetic client session);
- /auth/me (user "verify-user", account "Verify Account", session_kind "client");
- /governance, /authority, /agent-registry from the scenario's "registered" list;
- /decision/evaluate with the scenario's mode, verdict and decision ID;
- /decision/continuations and /decision/authorize from the scenario's "approved" list;
- /decision/execution with {"recorded": true}.

The scenario file is re-read on every request, so a journey can change Curia's answer between two tool calls:

    {"mode": "PROTECT", "verdict": "REVIEW_REQUIRED", "decision_id": "dec-verify-1",
     "reason": "needs a reviewer", "registered": [["deploy_service", "release"]],
     "approved": [{"decision_id": "dec-verify-1", "action": "deploy_service", "target": "prod",
                   "purpose": "release", "parameters": {"command": "echo deploy-prod"}}]}

"mode" is PROTECT, SHADOW or RECOMMEND; "verdict" is ALLOW, BLOCK, REVIEW_REQUIRED or MISSING_INFORMATION.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from tests.fake_curia import FakeCuria, Reply, Request  # noqa: E402

SESSION = "verify-client-session-not-a-secret"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--scenario", required=True, type=Path)
    ap.add_argument("--log", required=True, type=Path)
    ap.add_argument("--url-file", required=True, type=Path)
    args = ap.parse_args()

    def scenario() -> dict:
        return json.loads(args.scenario.read_text())

    fake = FakeCuria()
    fake.routes[("GET", "/auth/me")] = Reply(
        body={"name": "verify-user", "account_name": "Verify Account", "session_kind": "client"}
    )
    fake.routes[("POST", "/link/start")] = Reply(
        body={"code": "VRFY-0001", "link_url": "http://127.0.0.1/link", "poll": "poll-verify", "interval": 1}
    )
    fake.routes[("POST", "/link/poll")] = Reply(
        body={"status": "approved", "token": SESSION, "install": {"name": "verify-user - verify install"}}
    )

    def grants(_request: Request) -> Reply:
        return Reply(
            body={
                "grants": [
                    {"action": action, "purpose": purpose, "grantee": "verify-user"}
                    for action, purpose in scenario().get("registered", [])
                ]
            }
        )

    def evaluate(_request: Request) -> Reply:
        s = scenario()
        decision = {"decision_record_id": s["decision_id"]}
        verdict = {"verdict": s["verdict"], "reason": s.get("reason", "scenario reason"), **decision}
        return Reply(body={"operating_mode": s["mode"], "verdict": verdict, "decision_record": decision})

    def continuations(_request: Request) -> Reply:
        items = [
            {**{k: a[k] for k in ("action", "target", "purpose")}, "decision_record_id": a["decision_id"],
             "state": "APPROVED_RECHECK_REQUIRED", "created_at": "2026-01-01T00:00:00Z"}
            for a in scenario().get("approved", [])
        ]
        return Reply(body={"items": items, "count": len(items)})

    def authorize(request: Request) -> Reply:
        for approved in scenario().get("approved", []):
            if approved["decision_id"] == request.body.get("decision_record_id"):
                return Reply(
                    body={"decision_record_id": approved["decision_id"], "execution_allowed": True,
                          "status": "APPROVED", "action_request": {"parameters": approved["parameters"]}}
                )
        return Reply(404, {"error": "unknown decision"})

    fake.routes[("GET", "/authority")] = grants
    fake.routes[("POST", "/decision/evaluate")] = evaluate
    fake.routes[("GET", "/decision/continuations")] = continuations
    fake.routes[("POST", "/decision/authorize")] = authorize
    fake.routes[("POST", "/decision/execution")] = Reply(body={"recorded": True})

    serve = fake._serve

    def logged(handler) -> None:  # noqa: ANN001
        serve(handler)
        request = fake.requests[-1]
        with args.log.open("a") as log:
            log.write(json.dumps({"method": request.method, "path": request.path, "query": request.query,
                                  "body": request.body}) + "\n")

    fake._serve = logged
    fake.start()
    args.url_file.write_text(fake.url + "\n")
    while True:
        time.sleep(3600)


if __name__ == "__main__":
    main()
