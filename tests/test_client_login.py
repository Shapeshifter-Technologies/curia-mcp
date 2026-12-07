"""AH3: the standard-library client and the login link flow, against the fake Curia."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from curia_mcp import login as login_module
from curia_mcp.client import NOT_LINKED, SIGNED_OUT, CuriaError, ServerClient, state_dir, write_config
from tests.conftest import sentinel
from tests.fake_curia import FakeCuria, Reply

SRC = Path(__file__).resolve().parent.parent / "src"
PACKAGE = SRC / "curia_mcp"


def test_client_login_and_hook_import_without_mcp() -> None:
    """Run with -I -S: no site-packages at all, so the MCP SDK cannot be imported from anywhere."""
    code = (
        "import sys; sys.path.insert(0, sys.argv[1])\n"
        "import curia_mcp.client, curia_mcp.login, curia_mcp.hook, curia_mcp.hookmap\n"
        "try:\n    import mcp\nexcept ImportError:\n    pass\nelse:\n    raise SystemExit('mcp is importable')\n"
        "assert 'mcp' not in sys.modules, sorted(m for m in sys.modules if m.startswith('mcp'))\n"
        "print('ok')\n"
    )
    done = subprocess.run([sys.executable, "-I", "-S", "-c", code, str(SRC)], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "ok"


def test_no_module_imports_trustgraph() -> None:
    sources = sorted(PACKAGE.rglob("*.py"))
    assert sources
    for path in sources:
        assert "trustgraph" not in path.read_text(), path


def test_call_sends_bearer_and_json(fake: FakeCuria, token: str) -> None:
    fake.routes[("POST", "/echo")] = Reply(body={"ok": True})
    assert ServerClient(fake.url, token).call("POST", "/echo", {"a": 1}) == {"ok": True}
    (request,) = fake.calls("POST", "/echo")
    assert request.headers["authorization"] == f"Bearer {token}"
    assert request.headers["content-type"] == "application/json"
    assert request.body == {"a": 1}


def test_401_is_signed_out(fake: FakeCuria, token: str) -> None:
    fake.routes[("GET", "/auth/me")] = Reply(401, {"error": "unauthorized"})
    with pytest.raises(CuriaError) as caught:
        ServerClient(fake.url, token).call("GET", "/auth/me")
    assert str(caught.value) == SIGNED_OUT == "signed out: run curia-mcp login"
    assert caught.value.reason == "signed_out"


@pytest.mark.parametrize("status", [400, 403, 404, 500, 503])
def test_other_http_errors_name_the_status(fake: FakeCuria, token: str, status: int) -> None:
    fake.routes[("GET", "/x")] = Reply(status, {"error": "nope"})
    with pytest.raises(CuriaError) as caught:
        ServerClient(fake.url, token).call("GET", "/x")
    assert str(caught.value).startswith(f"Curia server HTTP {status}:")
    assert caught.value.status == status


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://example.com/client", "example.com/client"])
def test_non_http_server_url_is_refused_before_any_request(url: str, fake: FakeCuria) -> None:
    with pytest.raises(ValueError, match="must be an http or https URL"):
        ServerClient(url, "t")
    assert fake.requests == []


@pytest.mark.parametrize(
    "config", [None, {}, {"server": "http://127.0.0.1:1/client"}, {"client_session": "t"}, {"server": "", "x": 1}]
)
def test_from_config_not_linked(tmp_path: Path, config: dict | None) -> None:
    if config is not None:
        (tmp_path / "config.json").write_text(json.dumps(config))
    with pytest.raises(CuriaError) as caught:
        ServerClient.from_config(tmp_path)
    assert str(caught.value) == NOT_LINKED == "Curia MCP is not linked: run curia-mcp login"


def test_state_dir_precedence(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("CURIA_MCP_STATE_DIR", str(tmp_path / "env"))
    assert state_dir(str(tmp_path / "flag")) == tmp_path / "flag"
    assert state_dir() == tmp_path / "env"
    monkeypatch.delenv("CURIA_MCP_STATE_DIR")
    assert state_dir() == Path.home() / ".curia" / "mcp"


# --- login ----------------------------------------------------------------------------------------------------------


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """A fake clock that each sleep advances; returns the list of sleeps."""
    now = [1000.0]
    sleeps: list[float] = []

    def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        now[0] += seconds

    monkeypatch.setattr(login_module, "SLEEP", sleep)
    monkeypatch.setattr(login_module, "CLOCK", lambda: now[0])
    return sleeps


def _start(fake: FakeCuria, interval: object = 5, expires_in: int = 600) -> None:
    fake.routes[("POST", "/link/start")] = Reply(
        body={
            "code": "ABCD-1234",
            "link_url": "https://curia.example/link",
            "poll": "poll-1",
            "interval": interval,
            "expires_in": expires_in,
        }
    )


def test_login_links_and_stores_only_server_and_session(
    fake: FakeCuria, tmp_path: Path, token: str, clock: list[float], capsys: pytest.CaptureFixture[str]
) -> None:
    _start(fake)
    fake.routes[("POST", "/link/poll")] = [
        Reply(body={"status": "pending"}),
        Reply(body={"status": "approved", "token": token, "install": {"name": "agent-user - laptop MCP"}}),
    ]
    directory = tmp_path / "state"
    assert login_module.login(["--server", fake.url, "--state-dir", str(directory)]) == 0

    (start,) = fake.calls("POST", "/link/start")
    assert start.body["client_kind"] == "mcp"
    assert [r.body for r in fake.calls("POST", "/link/poll")] == [{"poll": "poll-1"}] * 2
    config_path = directory / "config.json"
    assert json.loads(config_path.read_text()) == {"server": fake.url, "client_session": token}
    assert stat.S_IMODE(os.stat(config_path).st_mode) == 0o600
    (me,) = fake.calls("GET", "/auth/me")
    assert me.headers["authorization"] == f"Bearer {token}"
    out, err = capsys.readouterr()
    assert "ABCD-1234" in out and "https://curia.example/link" in out
    assert "linked as agent-user (Acme)" in out
    assert token not in out + err
    assert clock == [5, 5]


def test_login_expired_code_exits_1_and_stores_nothing(
    fake: FakeCuria, tmp_path: Path, clock: list[float], capsys: pytest.CaptureFixture[str]
) -> None:
    _start(fake)
    fake.routes[("POST", "/link/poll")] = Reply(410, {"error": "expired"})
    assert login_module.login(["--server", fake.url, "--state-dir", str(tmp_path / "s")]) == 1
    assert "code expired" in capsys.readouterr().err
    assert not (tmp_path / "s" / "config.json").exists()


@pytest.mark.parametrize(("interval", "expected"), [(0, 1), (3, 3), (500, 60), (None, 5)])
def test_pending_poll_retried_at_bounded_interval(
    fake: FakeCuria, tmp_path: Path, token: str, clock: list[float], interval: object, expected: int
) -> None:
    _start(fake, interval=interval)
    fake.routes[("POST", "/link/poll")] = [
        Reply(body={"status": "pending"}),
        Reply(body={"status": "pending"}),
        Reply(body={"status": "approved", "token": token}),
    ]
    assert login_module.login(["--server", fake.url, "--state-dir", str(tmp_path / "s")]) == 0
    assert clock == [expected] * 3


def test_unreachable_while_polling_keeps_waiting_until_deadline(
    fake: FakeCuria,
    tmp_path: Path,
    clock: list[float],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _start(fake, interval=60, expires_in=600)
    fake.routes[("POST", "/link/poll")] = Reply(drop=True)
    assert login_module.login(["--server", fake.url, "--state-dir", str(tmp_path / "s")]) == 1
    out, err = capsys.readouterr()
    assert "still waiting" in out
    assert "linking failed" in err
    # 600 s plus 120 s of grace at 60 s per poll: waiting stops once the deadline has passed.
    assert sum(clock) >= 720
    assert sum(clock) <= 720 + 60
    assert not (tmp_path / "s" / "config.json").exists()


def test_other_poll_error_exits_at_once(
    fake: FakeCuria, tmp_path: Path, clock: list[float], capsys: pytest.CaptureFixture[str]
) -> None:
    _start(fake)
    fake.routes[("POST", "/link/poll")] = Reply(500, {"error": "boom"})
    assert login_module.login(["--server", fake.url, "--state-dir", str(tmp_path / "s")]) == 1
    assert len(fake.calls("POST", "/link/poll")) == 1
    assert "linking failed" in capsys.readouterr().err
    assert not (tmp_path / "s" / "config.json").exists()


def test_session_never_printed_even_when_me_fails(
    fake: FakeCuria, tmp_path: Path, clock: list[float], capfd: pytest.CaptureFixture[str]
) -> None:
    secret = sentinel("token")
    _start(fake)
    fake.routes[("POST", "/link/poll")] = Reply(body={"status": "approved", "token": secret})
    fake.routes[("GET", "/auth/me")] = Reply(500, {"error": "boom"})
    assert login_module.login(["--server", fake.url, "--state-dir", str(tmp_path / "s")]) == 0
    out, err = capfd.readouterr()
    assert "linked as install" in out
    assert secret not in out + err


def test_login_without_server_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert login_module.login(["--state-dir", str(tmp_path / "s")]) == 1
    assert "--server" in capsys.readouterr().err


def test_login_reuses_stored_server(fake: FakeCuria, tmp_path: Path, token: str, clock: list[float]) -> None:
    directory = tmp_path / "s"
    write_config(directory, fake.url, "old")
    _start(fake)
    fake.routes[("POST", "/link/poll")] = Reply(body={"status": "approved", "token": token})
    assert login_module.login(["--state-dir", str(directory)]) == 0
    assert json.loads((directory / "config.json").read_text())["client_session"] == token


def test_collected_code_fails(fake: FakeCuria, tmp_path: Path, clock: list[float]) -> None:
    _start(fake)
    fake.routes[("POST", "/link/poll")] = Reply(body={"status": "collected"})
    assert login_module.login(["--server", fake.url, "--state-dir", str(tmp_path / "s")]) == 1


def test_start_failure_exits_1(fake: FakeCuria, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert login_module.login(["--server", fake.url, "--state-dir", str(tmp_path / "s")]) == 1
    assert "cannot start a link" in capsys.readouterr().err
