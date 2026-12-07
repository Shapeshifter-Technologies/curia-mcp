"""``curia-mcp login``: link this install to a Curia user and store its client session.

The link flow: ``POST /link/start`` with ``client_kind: "mcp"``, print the code and the console's ``/link`` URL, poll
``POST /link/poll`` until a signed-in user approves the code there, then store only the server URL and the client
session in ``config.json`` (mode 0600) and print the user and account from ``GET /auth/me``. An expired code or a
failed link exits 1 and stores nothing. Standard library only (spec D22).
"""

from __future__ import annotations

import argparse
import os
import socket
import sys
import time

from .client import LOGIN, CuriaError, ServerClient, read_config, state_dir, write_config

PREFIX = "[curia-mcp]"
LINK_TIMEOUT = 15.0
UNREACHABLE_GRACE = 120  # seconds of polling an unreachable server beyond the code's lifetime
SLEEP = time.sleep  # the poll interval's sleep (tests replace it)
CLOCK = time.monotonic  # the deadline's clock (tests replace it)


class LinkFailed(Exception):
    """Linking stopped; the message says why. Nothing was stored."""


def _start(client: ServerClient) -> dict:
    try:
        return client.call("POST", "/link/start", {"client_kind": "mcp", "hostname": socket.gethostname() or "host"})
    except CuriaError as exc:
        raise LinkFailed(f"cannot start a link on {client.server}: {exc}") from None


def _poll_interval(started: dict) -> int:
    """The server's poll interval in seconds (5 when it gives none), bounded to 1-60."""
    interval = started.get("interval")
    return min(60, max(1, int(5 if interval is None else interval)))


def _poll_once(client: ServerClient, poll: str, deadline: float) -> dict | None:
    """One poll's answer, or None when the server is unreachable and the deadline has not passed yet."""
    try:
        return client.call("POST", "/link/poll", {"poll": poll})
    except CuriaError as exc:
        if exc.status == 410:
            raise LinkFailed(f"code expired: run {LOGIN} again") from None
        if exc.reason == "unreachable" and CLOCK() < deadline:
            print(f"{PREFIX} {exc}; still waiting", flush=True)
            return None
        raise LinkFailed(f"linking failed: {exc}") from None


def link(client: ServerClient) -> dict:
    """Start a link, print the code and URL, and poll until the code is approved; returns the approved answer (with
    ``token``). Raises ``LinkFailed`` when the code expires, the server refuses, or it stays unreachable too long."""
    started = _start(client)
    expires_in = int(started.get("expires_in") or 600)
    print(
        f"To link this MCP agent to your Curia account, open\n\n    {started['link_url']}\n\n"
        f"and enter the code\n\n    {started['code']}\n\nThe code is valid for {max(1, expires_in // 60)} minutes. "
        "Waiting for approval...",
        flush=True,
    )
    interval = _poll_interval(started)
    deadline = CLOCK() + expires_in + UNREACHABLE_GRACE
    while True:
        SLEEP(interval)
        result = _poll_once(client, started["poll"], deadline)
        if result is None or result.get("status") == "pending":
            continue
        if result.get("status") == "approved" and isinstance(result.get("token"), str) and result["token"]:
            return result
        raise LinkFailed(f"this code's session was already collected: run {LOGIN} again")


def _server_url(given: str | None, directory) -> str:
    server = given or read_config(directory).get("server") or os.environ.get("CURIA_MCP_SERVER_URL")
    if not isinstance(server, str) or not server:
        raise LinkFailed("no Curia server given: pass --server https://<your-curia-host>/client")
    return server.rstrip("/")


def login(argv: list[str]) -> int:
    """Link this install and store its client session; returns the exit status."""
    ap = argparse.ArgumentParser(prog=LOGIN, description="Link this MCP agent to your Curia user")
    ap.add_argument(
        "--server",
        help="the Curia server, e.g. https://curia.example.com/client (default: the stored one, else "
        "CURIA_MCP_SERVER_URL)",
    )
    ap.add_argument("--state-dir", help="where config.json is kept (default CURIA_MCP_STATE_DIR or ~/.curia/mcp)")
    args = ap.parse_args(argv)
    directory = state_dir(args.state_dir)
    try:
        server = _server_url(args.server, directory)
        result = link(ServerClient(server, None, LINK_TIMEOUT))
    except (LinkFailed, ValueError) as exc:
        print(f"{PREFIX} {exc}", file=sys.stderr)
        return 1
    token = result["token"]
    path = write_config(directory, server, token)
    install = (result.get("install") or {}).get("name") or "this MCP agent"
    try:
        me = ServerClient(server, token, LINK_TIMEOUT).call("GET", "/auth/me")
        print(f'{PREFIX} linked as {me.get("name")} ({me.get("account_name")}): install "{install}"')
    except CuriaError as exc:
        print(f'{PREFIX} linked as install "{install}", but {exc}')
    print(f"{PREFIX} client session stored in {path}")
    return 0
