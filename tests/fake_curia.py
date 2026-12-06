"""A fake Curia: a local HTTP server with scripted answers that records every request.

Routes answer from ``routes[(method, path)]``, where ``path`` excludes the query string. A route is a ``Reply``, a list
of replies (served in order, the last one repeated), or a function of the request returning a reply. Unscripted
routes answer 404. The governance routes start with an empty registry; ``register`` adds an action.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

ACTOR = "agent-user"


@dataclass
class Reply:
    status: int = 200
    body: Any = field(default_factory=dict)
    delay: float = 0.0
    drop: bool = False  # close the connection without answering


@dataclass
class Request:
    method: str
    path: str
    query: dict[str, list[str]]
    headers: dict[str, str]
    body: Any

    @property
    def raw(self) -> str:
        return json.dumps({"path": self.path, "query": self.query, "headers": self.headers, "body": self.body})


Route = Reply | list[Reply] | Callable[[Request], Reply]


class FakeCuria:
    def __init__(self) -> None:
        self.requests: list[Request] = []
        self.routes: dict[tuple[str, str], Route] = {}
        self.grants: list[dict] = []
        self.controls: list[dict] = []
        self._lock = threading.Lock()
        self.routes[("GET", "/auth/me")] = Reply(body={"name": ACTOR, "account_name": "Acme", "session_kind": "client"})
        self.routes[("GET", "/governance")] = lambda _r: Reply(body={"controls": self.controls})
        self.routes[("GET", "/authority")] = lambda _r: Reply(body={"grants": self.grants})
        self.routes[("GET", "/agent-registry")] = Reply(body={"agents": []})
        self.routes[("GET", "/decision/continuations")] = Reply(body={"items": [], "count": 0})
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                return

            def _handle(self) -> None:
                fake._serve(self)

            do_GET = _handle
            do_POST = _handle

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        self.thread = threading.Thread(target=self.httpd.serve_forever, args=(0.02,), daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.httpd.server_address[1]}/client"

    def start(self) -> FakeCuria:
        self.thread.start()
        return self

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()

    def register(self, action: str, purpose: str = "*") -> None:
        """Give the actor an active grant for ``action`` with ``purpose``."""
        self.grants.append({"id": f"g-{action}-{purpose}", "action": action, "purpose": purpose, "grantee": ACTOR})

    def calls(self, method: str | None = None, path: str | None = None) -> list[Request]:
        return [r for r in self.requests if (method is None or r.method == method) and (path is None or r.path == path)]

    def sequence(self) -> list[str]:
        return [f"{r.method} {r.path}" for r in self.requests]

    def _reply(self, request: Request) -> Reply:
        route = self.routes.get((request.method, request.path))
        if route is None:
            return Reply(404, {"error": "not_found"})
        if isinstance(route, Reply):
            return route
        if isinstance(route, list):
            with self._lock:
                return route.pop(0) if len(route) > 1 else route[0]
        return route(request)

    def _serve(self, handler: BaseHTTPRequestHandler) -> None:
        parts = urlsplit(handler.path)
        path = parts.path.removeprefix("/client")
        length = int(handler.headers.get("Content-Length") or 0)
        raw = handler.rfile.read(length) if length else b""
        request = Request(
            handler.command,
            path,
            parse_qs(parts.query),
            {k.lower(): v for k, v in handler.headers.items()},
            json.loads(raw) if raw else None,
        )
        with self._lock:
            self.requests.append(request)
        reply = self._reply(request)
        if reply.delay:
            time.sleep(reply.delay)
        if reply.drop:
            handler.close_connection = True
            return
        data = json.dumps(reply.body).encode()
        handler.send_response(reply.status)
        handler.send_header("Content-Type", "application/json")
        handler.send_header("Content-Length", str(len(data)))
        handler.end_headers()
        handler.wfile.write(data)
