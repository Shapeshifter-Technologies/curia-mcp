"""The Curia server client: the install's state directory, its ``config.json`` and HTTP calls with its client session.

Standard library only (spec D22): the hook and ``login`` import this module and must start without the MCP SDK.

``config.json`` in the state directory (``--state-dir``, else ``CURIA_MCP_STATE_DIR``, else ``~/.curia/mcp``) holds
only the server URL and the client session, readable by its owner only. The client session is a credential: it is
sent only in the ``Authorization`` header and never appears in a message, an argument or another file.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

DEFAULT_STATE_DIR = Path("~/.curia/mcp")
LOGIN = "curia-mcp login"
NOT_LINKED = f"Curia MCP is not linked: run {LOGIN}"
SIGNED_OUT = f"signed out: run {LOGIN}"
ALLOWED_SCHEMES = ("http", "https")
DEFAULT_TIMEOUT = 180.0


class CuriaError(RuntimeError):
    """A Curia call that failed. ``status`` is the HTTP status, or None when Curia was not reached or the install is
    not linked; ``reason`` says which: ``not_linked``, ``signed_out``, ``unreachable`` or ``http``."""

    def __init__(self, message: str, reason: str, status: int | None = None):
        super().__init__(message)
        self.reason = reason
        self.status = status


class UnsupportedURLScheme(ValueError):
    """A configured URL whose scheme is not http or https (urllib would also open file:, ftp: and data: URLs)."""


def require_http_url(url: str, what: str = "URL") -> str:
    """Return ``url`` unchanged if its scheme is http or https; otherwise raise, naming only the scheme (the URL itself
    may carry credentials)."""
    scheme = urlsplit(url).scheme.lower()
    if scheme not in ALLOWED_SCHEMES:
        shown = f"{scheme!r}" if scheme else "no scheme"
        raise UnsupportedURLScheme(f"{what} must be an http or https URL ({shown} given)")
    return url


def state_dir(value: str | os.PathLike[str] | None = None) -> Path:
    """The state directory: ``value`` (``--state-dir``), else ``CURIA_MCP_STATE_DIR``, else ``~/.curia/mcp``."""
    return Path(value or os.environ.get("CURIA_MCP_STATE_DIR") or DEFAULT_STATE_DIR).expanduser()


def read_config(directory: Path) -> dict:
    """``config.json`` of ``directory``, or ``{}`` when it is absent or not a JSON object."""
    try:
        config = json.loads((directory / "config.json").read_text())
    except (OSError, ValueError):
        return {}
    return config if isinstance(config, dict) else {}


def write_config(directory: Path, server: str, client_session: str) -> Path:
    """Write ``config.json`` with exactly ``server`` and ``client_session``, readable by its owner only."""
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "config.json"
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w") as out:
        out.write(json.dumps({"server": server, "client_session": client_session}, indent=2))
    os.chmod(path, 0o600)
    return path


class ServerClient:
    """The Curia server, called with the install's client session (or with none, for the link flow)."""

    def __init__(self, server: str, token: str | None, timeout: float = DEFAULT_TIMEOUT):
        self.server = require_http_url(server, "the Curia server URL").rstrip("/")
        self.token = token
        self.timeout = timeout

    @classmethod
    def from_config(cls, directory: Path, timeout: float = DEFAULT_TIMEOUT) -> ServerClient:
        """The client of the install linked in ``directory``; raises ``NOT_LINKED`` when it is not linked."""
        config = read_config(Path(directory))
        server, token = config.get("server"), config.get("client_session")
        if not isinstance(server, str) or not server or not isinstance(token, str) or not token:
            raise CuriaError(NOT_LINKED, "not_linked")
        return cls(server, token, timeout)

    def call(self, method: str, path: str, body: dict | None = None):
        """Send one JSON request and return the decoded JSON answer."""
        req = urllib.request.Request(self.server + path, method=method)
        req.add_header("Content-Type", "application/json")
        if self.token:
            req.add_header("Authorization", f"Bearer {self.token}")
        raw = json.dumps(body).encode() if body is not None else None
        try:
            with urllib.request.urlopen(req, data=raw, timeout=self.timeout) as resp:  # nosec B310  # scheme checked by require_http_url
                return json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            if exc.code == 401 and self.token:
                raise CuriaError(SIGNED_OUT, "signed_out", 401) from None
            detail = exc.read().decode("utf-8", "replace")[:1000]
            raise CuriaError(f"Curia server HTTP {exc.code}: {detail}", "http", exc.code) from None
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            cause = getattr(exc, "reason", exc)
            raise CuriaError(f"Curia unreachable at {self.server}: {cause}", "unreachable") from None
