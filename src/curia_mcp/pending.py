"""``hook-pending.json``: the decision a gated call that ran is executed under, from PreToolUse to PostToolUse.

``{tool_use_id: {"decision_record_id": ..., "created_at": ...}}`` in the state directory, mode 0600, rewritten
atomically under an exclusive lock (``hook-pending.lock``) so concurrent hook processes keep each other's entries.
Entries older than 24 hours are dropped by every run. It never holds tool input or output. Standard library only.
"""

from __future__ import annotations

import contextlib
import json
import os
import tempfile
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path

try:
    import fcntl
except ImportError:  # not POSIX: concurrent hook runs are not serialized
    fcntl = None

FILENAME = "hook-pending.json"
LOCKNAME = "hook-pending.lock"
MAX_AGE = timedelta(hours=24)


def now() -> datetime:
    return datetime.now(timezone.utc)


@contextlib.contextmanager
def _locked(directory: Path) -> Iterator[None]:
    directory.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(directory / LOCKNAME, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        if fcntl is not None:
            fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        os.close(descriptor)


def _fresh(entry: object, cutoff: datetime) -> bool:
    if not isinstance(entry, dict) or not isinstance(entry.get("decision_record_id"), str):
        return False
    try:
        created = datetime.fromisoformat(str(entry.get("created_at")))
    except ValueError:
        return False
    return created.tzinfo is not None and created >= cutoff


def _load(path: Path) -> object:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def _unexpired(raw: object) -> dict[str, dict]:
    if not isinstance(raw, dict):
        return {}
    cutoff = now() - MAX_AGE
    return {key: entry for key, entry in raw.items() if _fresh(entry, cutoff)}


def _write(directory: Path, entries: dict[str, dict]) -> None:
    descriptor, temporary = tempfile.mkstemp(prefix=".hook-pending.", dir=directory)
    try:
        with os.fdopen(descriptor, "w") as out:
            json.dump(entries, out)
        os.chmod(temporary, 0o600)
        os.replace(temporary, directory / FILENAME)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def _update(directory: Path, tool_use_id: str | None, decision_id: str | None) -> str | None:
    """Drop expired entries and set (``decision_id``) or remove (None) the entry of ``tool_use_id``, if given; returns
    the removed entry's decision ID."""
    path = directory / FILENAME
    with _locked(directory):
        raw = _load(path)
        entries = _unexpired(raw)
        removed = entries.pop(tool_use_id, None) if tool_use_id is not None else None
        if tool_use_id is not None and decision_id is not None:
            entries[tool_use_id] = {"decision_record_id": decision_id, "created_at": now().isoformat()}
        if entries != raw:
            _write(directory, entries)
    return removed["decision_record_id"] if removed else None


def remember(directory: Path, tool_use_id: str, decision_id: str) -> None:
    _update(directory, tool_use_id, decision_id)


def take(directory: Path, tool_use_id: str) -> str | None:
    """Remove and return the decision ID remembered for ``tool_use_id``, if any."""
    if not (directory / FILENAME).exists():
        return None
    return _update(directory, tool_use_id, None)


def prune(directory: Path) -> None:
    """Drop expired entries (a run that remembers and takes nothing)."""
    if (directory / FILENAME).exists():
        _update(directory, None, None)
