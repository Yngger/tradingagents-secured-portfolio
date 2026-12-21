"""SEC-02: append-only, hash-chained audit log.

Each line is one JSON object. Its ``hash`` is the SHA-256 of the canonical JSON
of every field except ``hash`` itself, including the previous entry's hash, so
editing, deleting or reordering any line breaks the chain at or after that line.
Sensitive values are redacted before they reach the file.

The log is written with ``O_APPEND`` and an advisory file lock, one line per
write, so concurrent threads and cooperating processes cannot interleave lines.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from tradingagents.security.redact import redact, redact_mapping

GENESIS_HASH = "0" * 64
try:  # pragma: no cover - platform specific
    import fcntl
except ImportError:  # pragma: no cover - Windows fallback
    fcntl = None  # type: ignore[assignment]


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def compute_entry_hash(entry: dict[str, Any]) -> str:
    """Hash every field except ``hash`` using canonical JSON."""
    payload = {key: value for key, value in entry.items() if key != "hash"}
    return hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class AuditVerification:
    valid: bool
    entries: int
    error: str | None = None
    failed_at: int | None = None


@contextlib.contextmanager
def _locked_file(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        if fcntl is not None:
            fcntl.flock(fd, fcntl.LOCK_EX)
        yield fd
    finally:
        if fcntl is not None:
            with contextlib.suppress(OSError):
                fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


class AuditLog:
    """Hash-chained JSONL audit log at ``path``."""

    def __init__(self, path: str | os.PathLike[str]):
        self.path = Path(path).expanduser()
        self._lock = threading.Lock()
        self._seq = 0
        self._last_hash = GENESIS_HASH
        self._initialise_from_disk()

    def _initialise_from_disk(self) -> None:
        if not self.path.exists():
            return
        raw_lines = [line for line in self.path.read_text(encoding="utf-8").splitlines() if line.strip()]
        if not raw_lines:
            return
        try:
            last = json.loads(raw_lines[-1])
        except json.JSONDecodeError as exc:
            raise ValueError(f"audit log {self.path} has an unreadable last entry") from exc
        self._seq = int(last.get("seq", 0))
        self._last_hash = str(last.get("hash", GENESIS_HASH))

    def append(self, event: str, *, actor: str = "system", data: dict[str, Any] | None = None) -> dict[str, Any]:
        """Append one event and return the entry that was written."""
        with self._lock, _locked_file(self.path) as fd:
            self._initialise_from_disk()
            entry: dict[str, Any] = {
                "seq": self._seq + 1,
                "timestamp": _utc_now(),
                "event": redact(str(event)),
                "actor": redact(str(actor)),
                "data": redact_mapping(data or {}),
                "prev_hash": self._last_hash,
            }
            entry["hash"] = compute_entry_hash(entry)
            line = _canonical(entry) + "\n"
            os.write(fd, line.encode("utf-8"))
            os.fsync(fd)
            self._seq = entry["seq"]
            self._last_hash = entry["hash"]
            return entry

    def read_entries(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        return [
            json.loads(line)
            for line in self.path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    def verify(self) -> AuditVerification:
        """Recompute the whole chain and report the first invalid entry."""
        if not self.path.exists():
            return AuditVerification(valid=True, entries=0)
        previous = GENESIS_HASH
        count = 0
        try:
            lines = [line for line in self.path.read_text(encoding="utf-8").splitlines() if line.strip()]
        except OSError as exc:
            return AuditVerification(valid=False, entries=0, error=f"unreadable: {exc}", failed_at=1)
        for index, line in enumerate(lines, start=1):
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                return AuditVerification(valid=False, entries=count, error="invalid_json", failed_at=index)
            if not isinstance(entry, dict):
                return AuditVerification(valid=False, entries=count, error="entry_not_object", failed_at=index)
            if entry.get("seq") != index:
                return AuditVerification(valid=False, entries=count, error="sequence_mismatch", failed_at=index)
            if entry.get("prev_hash") != previous:
                return AuditVerification(valid=False, entries=count, error="previous_hash_mismatch", failed_at=index)
            expected = compute_entry_hash(entry)
            if entry.get("hash") != expected:
                return AuditVerification(valid=False, entries=count, error="hash_mismatch", failed_at=index)
            previous = expected
            count = index
        return AuditVerification(valid=True, entries=count)
