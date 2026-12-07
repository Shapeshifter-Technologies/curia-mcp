"""Curia's MCP server (stdio): the governance and decision tools, each calling the Curia server as the linked install.

Every tool reads ``config.json`` when called, so a ``curia-mcp login`` while the server runs takes effect. The server
fixes what an install's client session may reach: its reads, Ask and the decision lifecycle, as its user and nothing
more. Only this module imports the MCP SDK.
"""

from __future__ import annotations

import time
from pathlib import Path
from urllib.parse import urlencode

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from . import governance
from .client import NOT_LINKED, SIGNED_OUT, CuriaError, ServerClient

# Client errors whose text tells the agent what to do. Anything else (a 5xx, an unreachable server) reaches the agent
# only as the SDK's generic tool error, so no server-side detail leaks.
PASSED_STATUSES = (400, 403, 404, 409, 422)
REVIEW_STATES = {"REVIEW_REQUIRED", "REVIEW_PENDING", "DECIDED", "PENDING_REVIEW"}
SLEEP = time.sleep  # the approval wait's sleep (tests replace it)


def tool_error(exc: CuriaError) -> ToolError | None:
    """The ToolError to show the agent for ``exc``, or None when its detail must stay hidden."""
    if str(exc) in (NOT_LINKED, SIGNED_OUT) or exc.status in PASSED_STATUSES:
        return ToolError(str(exc))
    return None


def wait_for_authorization(
    authorize, decision_record_id: str, timeout_seconds: int = 90, poll_seconds: float = 2.0
) -> dict:
    """Poll ``authorize`` until execution is allowed, the decision leaves review, or ``timeout_seconds`` pass.

    Never executes the action. Each poll uses the server's current policy gate.
    """
    if not decision_record_id or not decision_record_id.strip():
        raise ValueError("decision_record_id is required")
    if not isinstance(timeout_seconds, int) or isinstance(timeout_seconds, bool) or not 0 <= timeout_seconds <= 120:
        raise ValueError("timeout_seconds must be an integer between 0 and 120")
    deadline = time.monotonic() + timeout_seconds
    while True:
        result = governance.agent_authorization_response(authorize(decision_record_id))
        if result.get("execution_allowed"):
            return {
                **result,
                "continuation": "AGENT_MUST_EXECUTE",
                "message": "Curia authorizes this action now. The agent must execute it; Curia has not executed it.",
            }
        if result.get("verdict") != "REVIEW_REQUIRED" or result.get("status") not in REVIEW_STATES:
            return {
                **result,
                "continuation": "NOT_AUTHORIZED",
                "message": "No execution. Resolve the decision or re-evaluate as instructed by Curia.",
            }
        if time.monotonic() >= deadline:
            return {
                **result,
                "continuation": "AWAITING_AGENT_CONTINUATION",
                "message": "Still awaiting review. Nothing executed. Retry later, or use list_action_continuations "
                "after reconnecting, and recheck the exact decision before execution.",
            }
        SLEEP(min(poll_seconds, max(0.0, deadline - time.monotonic())))


def build_server(state_dir: Path) -> MCPServer:
    """The MCP server with Curia's nine tools for the install linked in ``state_dir``."""

    def _call(method: str, path: str, body: dict | None = None):
        try:
            return ServerClient.from_config(state_dir).call(method, path, body)
        except CuriaError as exc:
            shown = tool_error(exc)
            if shown is not None:
                raise shown from None
            raise

    def _authorize(decision_record_id: str) -> dict:
        return _call("POST", "/decision/authorize", {"decision_record_id": decision_record_id})

    mcp = MCPServer("Curia")

    @mcp.tool()
    def ask_curia(question: str, budget: int = 400) -> dict:
        """Ask Curia about evidence from Sources connected and synced in Curia.

        Source credentials are configured in Curia Sources, NOT in the Claude/Codex MCP client. Only indexed
        evidence is available here.
        """
        return _call("POST", "/ask", {"question": question, "budget": budget, "record": True})

    @mcp.tool()
    def list_governed_actions() -> dict:
        """Discover registered business actions and purpose/parameter names.

        Call before proposing consequential operations. Never guess identifiers: choose a registered action, and ask
        for clarification when an operation is not mapped. Discovery is not permission to execute or proof of
        enforcement coverage.
        """
        return governance.registered_actions(_call)

    @mcp.tool()
    def get_action_context(action: str, target: str, purpose: str) -> dict:
        """Get current applicable policy, delegated limits, and outcomes BEFORE proposing an action.

        First use list_governed_actions to discover registered action and purpose strings. The server derives the
        actor from this MCP install's authenticated user; this is guidance, not an execution grant. Call
        check_action with exact parameters before taking any consequential action.
        """
        query = urlencode({"action": action, "target": target, "purpose": purpose})
        context = _call("GET", "/decision/action-context?" + query)
        if governance.is_shadow(context):
            return {"operating_mode": "SHADOW", "observation_only": True, "authorization": "NOT_EVALUATED"}
        return context

    @mcp.tool()
    def check_action(
        actor: str,
        action: str,
        target: str,
        purpose: str,
        parameters: dict | None = None,
        correlation_id: str | None = None,
    ) -> dict:
        """Observe (Shadow), advise (Recommend), or gate (Protect) an action.

        An action or purpose that is not registered is answered MAPPING_REQUIRED and no decision is created. In
        Shadow, Curia stores its assessment internally but returns NO agent-facing verdict, warnings, suggestions or
        approval requests.
        """
        extra = {"actor": actor, **({"correlation_id": correlation_id} if correlation_id else {})}
        return governance.evaluate(_call, action, target, purpose, parameters, extra)

    @mcp.tool()
    def list_action_continuations(limit: int = 20) -> dict:
        """After an approval wait times out or the agent restarts, find YOUR unfinished Curia actions.

        A read-only inbox scoped to the authenticated agent; call authorize_execution for the chosen exact decision
        ID before execution. REVIEW_PENDING is not a grant. If an action already executed, reconcile its state
        instead of retrying. This tool does not restart sessions or execute actions.
        """
        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 100:
            raise ToolError("limit must be an integer between 1 and 100")
        return _call("GET", "/decision/continuations?" + urlencode({"limit": limit}))

    @mcp.tool()
    def authorize_execution(decision_record_id: str) -> dict:
        """Check the immutable Curia decision lifecycle immediately before execution.

        In Protect mode, execution_allowed follows the recorded Curia verdict and approval lifecycle. Recommend is
        advisory and exposes the verdict. Shadow returns only observation status. If the mode has become Protect since
        the decision was made and the decision would not be executable under Protect, the status is
        REEVALUATE_REQUIRED (execution_allowed is false): call check_action again. This tool never records approval.
        """
        return governance.agent_authorization_response(_authorize(decision_record_id))

    @mcp.tool()
    def wait_for_action_approval(decision_record_id: str, timeout_seconds: int = 90) -> dict:
        """Wait for Curia reviewer approval within THIS tool call (0-120 seconds).

        On REVIEW_REQUIRED, call this with the decision ID. This tool NEVER executes the action or resumes a
        disconnected conversation. If it times out, stop and explain that the agent must be resumed; use
        list_action_continuations to find pending actions after reconnecting; do not claim the action completed.
        """
        try:
            return wait_for_authorization(_authorize, decision_record_id, timeout_seconds)
        except ValueError as exc:
            raise ToolError(str(exc)) from None

    @mcp.tool()
    def record_execution(decision_record_id: str, status: str, details: dict | None = None) -> dict:
        """Record whether/how the approved action actually executed."""
        body = {"decision_record_id": decision_record_id, "status": status, "details": details or {}}
        return _call("POST", "/decision/execution", body)

    @mcp.tool()
    def record_outcome(decision_record_id: str, status: str, details: dict | None = None) -> dict:
        """Record the observed outcome so Curia can learn from decision results."""
        body = {"decision_record_id": decision_record_id, "status": status, "details": details or {}}
        return _call("POST", "/decision/outcome", body)

    return mcp


def serve(state_dir: Path) -> None:
    build_server(state_dir).run()
