"""SEC-02 tests: hash-chained, tamper-evident audit log."""

from __future__ import annotations

import json
import os
import stat

import pytest

from tradingagents.security.audit import AuditLog, compute_entry_hash
from tradingagents.security.redact import REDACTED


def test_empty_log_verifies(tmp_path):
    log = AuditLog(tmp_path / "audit.jsonl")
    verdict = log.verify()
    assert verdict.valid is True
    assert verdict.entries == 0
    assert log.read_entries() == []


def test_append_builds_a_hash_chain(tmp_path):
    log = AuditLog(tmp_path / "audit.jsonl")
    first = log.append("service_started", data={"environment": "test"})
    second = log.append("job_queued", actor="key-fp", data={"job_id": "abc"})
    assert first["seq"] == 1
    assert first["prev_hash"] == "0" * 64
    assert second["seq"] == 2
    assert second["prev_hash"] == first["hash"]
    assert second["hash"] == compute_entry_hash(second)
    verdict = log.verify()
    assert verdict.valid is True
    assert verdict.entries == 2
    assert [e["event"] for e in log.read_entries()] == ["service_started", "job_queued"]


def test_reopening_continues_the_chain(tmp_path):
    path = tmp_path / "audit.jsonl"
    first_log = AuditLog(path)
    first = first_log.append("one")
    second_log = AuditLog(path)
    second = second_log.append("two")
    assert second["seq"] == 2
    assert second["prev_hash"] == first["hash"]
    assert second_log.verify().valid is True


def test_editing_an_entry_breaks_the_chain(tmp_path):
    path = tmp_path / "audit.jsonl"
    log = AuditLog(path)
    log.append("one")
    log.append("two", data={"rating": "Buy"})
    log.append("three")
    lines = path.read_text(encoding="utf-8").splitlines()
    tampered = json.loads(lines[1])
    tampered["data"]["rating"] = "Sell"
    lines[1] = json.dumps(tampered, sort_keys=True, separators=(",", ":"))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    verdict = log.verify()
    assert verdict.valid is False
    assert verdict.failed_at == 2
    assert verdict.error == "hash_mismatch"


def test_deleting_the_first_entry_is_detected(tmp_path):
    path = tmp_path / "audit.jsonl"
    log = AuditLog(path)
    log.append("one")
    log.append("two")
    lines = path.read_text(encoding="utf-8").splitlines()
    path.write_text(lines[1] + "\n", encoding="utf-8")
    verdict = log.verify()
    assert verdict.valid is False
    assert verdict.failed_at == 1
    assert verdict.error in {"sequence_mismatch", "previous_hash_mismatch"}


def test_reordering_entries_is_detected(tmp_path):
    path = tmp_path / "audit.jsonl"
    log = AuditLog(path)
    log.append("one")
    log.append("two")
    lines = path.read_text(encoding="utf-8").splitlines()
    path.write_text("\n".join(reversed(lines)) + "\n", encoding="utf-8")
    assert log.verify().valid is False


def test_malformed_line_is_detected(tmp_path):
    path = tmp_path / "audit.jsonl"
    log = AuditLog(path)
    log.append("one")
    with path.open("a", encoding="utf-8") as handle:
        handle.write("{not json}\n")
    verdict = log.verify()
    assert verdict.valid is False
    assert verdict.error == "invalid_json"
    assert verdict.failed_at == 2


def test_secrets_are_redacted_before_being_written(tmp_path):
    path = tmp_path / "audit.jsonl"
    log = AuditLog(path)
    secret = "sk-proj-" + "Z" * 36
    log.append(
        "auth_failed",
        actor="anonymous",
        data={"header": f"Bearer {'T' * 24}", "api_key": secret, "note": f"token was {secret}"},
    )
    raw = path.read_text(encoding="utf-8")
    assert secret not in raw
    assert "T" * 24 not in raw
    entry = log.read_entries()[0]
    assert entry["data"]["api_key"] == REDACTED
    assert entry["data"]["header"] == REDACTED


def test_log_file_is_owner_only(tmp_path):
    path = tmp_path / "nested" / "audit.jsonl"
    AuditLog(path).append("one")
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_unreadable_last_entry_raises_on_init(tmp_path):
    path = tmp_path / "audit.jsonl"
    path.write_text("{broken\n", encoding="utf-8")
    with pytest.raises(ValueError):
        AuditLog(path)
