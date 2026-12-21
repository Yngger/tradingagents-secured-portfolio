"""SEC-03 / OBS tests: authenticated, rate-limited, audited analysis API."""

from __future__ import annotations

import hashlib
import threading
import time
from contextlib import contextmanager

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from tradingagents.api.app import create_app  # noqa: E402
from tradingagents.api.config import ApiSettings  # noqa: E402
from tradingagents.api.runner import DeterministicRunner  # noqa: E402
from tradingagents.api.schemas import AnalysisRequest  # noqa: E402
from tradingagents.api.store import RunnerResult  # noqa: E402
from tradingagents.security.audit import AuditLog  # noqa: E402

KEY_A = "key-a-0123456789abcdef"
KEY_B = "key-b-0123456789abcdef"
HEADERS_A = {"X-API-Key": KEY_A}
HEADERS_B = {"X-API-Key": KEY_B}
VALID_BODY = {"ticker": "nvda", "trade_date": "2026-11-19"}


def _settings(tmp_path, **overrides):
    defaults = {
        "api_keys": (KEY_A,),
        "demo_mode": True,
        "audit_log_path": tmp_path / "audit.jsonl",
        "rate_limit_per_minute": 1000,
    }
    defaults.update(overrides)
    return ApiSettings(**defaults)


@contextmanager
def _client(tmp_path, *, overrides=None, app_kwargs=None, raise_server_exceptions=True):
    settings = _settings(tmp_path, **(overrides or {}))
    app = create_app(settings, **(app_kwargs or {}))
    with TestClient(app, raise_server_exceptions=raise_server_exceptions) as client:
        yield client, app, settings


def _wait_job(client, job_id, headers, timeout=5.0):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        response = client.get(f"/api/v1/analyses/{job_id}", headers=headers)
        assert response.status_code == 200, response.text
        last = response.json()
        if last["status"] in ("succeeded", "failed"):
            return last
        time.sleep(0.02)
    raise AssertionError(f"job did not finish in time: {last}")


class BlockingRunner:
    def __init__(self):
        self.started = threading.Event()
        self.release = threading.Event()

    def run(self, request):
        self.started.set()
        if not self.release.wait(timeout=5):
            raise RuntimeError("test runner timed out")
        return RunnerResult(rating="Hold", decision="Rating: Hold", guard_passed=True)


class FailingRunner:
    def __init__(self, message):
        self.message = message

    def run(self, request):
        raise RuntimeError(self.message)


class GuardFailureRunner:
    def run(self, request):
        return RunnerResult(
            rating="REVIEW",
            decision="Rating: REVIEW",
            guard_passed=False,
            report_html="<!doctype html><html><body>REVIEW</body></html>",
        )


def test_settings_reject_weak_or_missing_keys():
    with pytest.raises(ValueError):
        ApiSettings(api_keys=())
    with pytest.raises(ValueError):
        ApiSettings(api_keys=("short",))
    with pytest.raises(ValueError):
        ApiSettings(api_keys=("key with spaces 0123456789",))
    with pytest.raises(ValueError):
        ApiSettings(api_keys=(KEY_A,), cors_origins=("*",))
    with pytest.raises(ValueError):
        ApiSettings(api_keys=(KEY_A,), rate_limit_per_minute=0)


def test_settings_from_env_parses_and_fails_closed():
    with pytest.raises(RuntimeError):
        ApiSettings.from_env({})
    settings = ApiSettings.from_env(
        {
            "TRADINGAGENTS_API_KEYS": f"{KEY_A}, {KEY_B}",
            "TRADINGAGENTS_ENV": "production",
            "TRADINGAGENTS_RATE_LIMIT_PER_MINUTE": "7",
            "TRADINGAGENTS_AUDIT_LOG_PATH": "/tmp/audit.jsonl",
            "TRADINGAGENTS_CORS_ORIGINS": "https://app.example",
            "TRADINGAGENTS_API_DEMO": "true",
        }
    )
    assert settings.api_keys == (KEY_A, KEY_B)
    assert settings.is_production is True
    assert settings.allow_docs is False
    assert settings.rate_limit_per_minute == 7
    assert settings.demo_mode is True
    assert settings.cors_origins == ("https://app.example",)
    with pytest.raises(RuntimeError):
        ApiSettings.from_env({"TRADINGAGENTS_API_KEYS": KEY_A, "TRADINGAGENTS_MAX_BODY_BYTES": "abc"})


def test_authenticate_is_constant_time_style_and_returns_fingerprints():
    settings = ApiSettings(api_keys=(KEY_A, KEY_B))
    fingerprint_a = hashlib.sha256(KEY_A.encode()).hexdigest()[:16]
    assert settings.authenticate(KEY_A) == fingerprint_a
    assert settings.authenticate(KEY_B) == hashlib.sha256(KEY_B.encode()).hexdigest()[:16]
    assert settings.authenticate("wrong-key-0123456789") is None
    assert settings.authenticate(None) is None
    assert settings.authenticate("") is None


def test_health_endpoints_are_public_and_carry_security_headers(tmp_path):
    with _client(tmp_path) as (client, _app, _settings):
        response = client.get("/healthz")
        assert response.status_code == 200
        assert response.json()["status"] == "ok"
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert response.headers["X-Frame-Options"] == "DENY"
        assert response.headers["Referrer-Policy"] == "no-referrer"
        assert response.headers["Cache-Control"] == "no-store"
        assert response.headers["Content-Security-Policy"] == "default-src 'none'; frame-ancestors 'none'"
        assert response.headers["X-Request-ID"]

        ready = client.get("/readyz")
        assert ready.status_code == 200
        assert ready.json() == {"status": "ready", "audit_ok": True}


def test_request_id_is_echoed_only_when_well_formed(tmp_path):
    with _client(tmp_path) as (client, _app, _settings):
        good = client.get("/healthz", headers={"X-Request-ID": "req-123_ok"})
        assert good.headers["X-Request-ID"] == "req-123_ok"
        bad = client.get("/healthz", headers={"X-Request-ID": "bad id! <script>"})
        assert bad.headers["X-Request-ID"] != "bad id! <script>"
        assert len(bad.headers["X-Request-ID"]) == 32


def test_unknown_routes_return_uniform_json_errors_with_headers(tmp_path):
    with _client(tmp_path) as (client, _app, _settings):
        response = client.get("/no-such-route")
        assert response.status_code == 404
        payload = response.json()
        assert payload["error"]["code"] == "not_found"
        assert payload["error"]["request_id"] == response.headers["X-Request-ID"]
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert response.headers["Content-Security-Policy"].startswith("default-src 'none'")


def test_auth_is_required_and_failures_are_audited_without_keys(tmp_path):
    with _client(tmp_path) as (client, app, _settings):
        missing = client.get("/api/v1/analyses/" + "0" * 32)
        assert missing.status_code == 401
        assert missing.json()["error"]["code"] == "unauthorized"
        assert "WWW-Authenticate" in missing.headers
        assert missing.headers["X-Content-Type-Options"] == "nosniff"

        wrong = client.post("/api/v1/analyses", json=VALID_BODY, headers={"X-API-Key": "wrong-key-0123456789"})
        assert wrong.status_code == 401
        metrics_denied = client.get("/metrics")
        assert metrics_denied.status_code == 401

        raw_audit = (tmp_path / "audit.jsonl").read_text(encoding="utf-8")
        assert KEY_A not in raw_audit
        assert "wrong-key-0123456789" not in raw_audit
        assert "auth_failed" in raw_audit
        verdict = app.state.audit_log.verify()
        assert verdict.valid is True
        assert verdict.entries >= 3


def test_create_poll_report_metrics_and_audit_chain(tmp_path):
    with _client(tmp_path) as (client, app, _settings):
        created = client.post("/api/v1/analyses", json=VALID_BODY, headers=HEADERS_A)
        assert created.status_code == 202
        body = created.json()
        job_id = body["id"]
        assert len(job_id) == 32
        assert body["status"] == "queued"
        assert body["ticker"] == "NVDA"
        assert body["analysts"] == ["market", "news"]
        assert created.headers["Location"] == f"/api/v1/analyses/{job_id}"
        assert created.headers["Idempotent-Replayed"] == "false"
        assert "report_html" not in body

        finished = _wait_job(client, job_id, HEADERS_A)
        assert finished["status"] == "succeeded"
        assert finished["error"] is None
        assert finished["result"]["rating"] == "Hold"
        assert finished["result"]["guard_passed"] is True
        assert "Rating: Hold" in finished["result"]["decision"]
        assert "usage" in finished["result"]
        assert "report_html" not in finished["result"]

        report = client.get(f"/api/v1/analyses/{job_id}/report", headers=HEADERS_A)
        assert report.status_code == 200
        assert report.headers["content-type"].startswith("text/html")
        assert "sandbox" in report.headers["Content-Security-Policy"]
        assert "NVDA" in report.text
        assert report.headers["X-Content-Type-Options"] == "nosniff"

        metrics = client.get("/metrics", headers=HEADERS_A)
        assert metrics.status_code == 200
        assert "tradingagents_api_http_requests_total" in metrics.text
        assert "tradingagents_api_jobs_created_total 1" in metrics.text
        assert "tradingagents_api_jobs_succeeded_total 1" in metrics.text

        verdict = app.state.audit_log.verify()
        assert verdict.valid is True
        events = [entry["event"] for entry in app.state.audit_log.read_entries()]
        for expected in ("service_started", "job_queued", "job_started", "job_completed"):
            assert expected in events
        raw_audit = (tmp_path / "audit.jsonl").read_text(encoding="utf-8")
        assert KEY_A not in raw_audit
        assert app.state.store.view(job_id, app.state.settings.authenticate(KEY_A)) is not None


def test_validation_errors_are_uniform_and_strict(tmp_path):
    with _client(tmp_path) as (client, _app, _settings):
        cases = [
            ({**VALID_BODY, "extra": "x"}, 422),
            ({"ticker": "../../etc/passwd", "trade_date": "2026-11-19"}, 422),
            ({"ticker": "NVDA", "trade_date": "2999-01-01"}, 422),
            ({"ticker": "NVDA", "trade_date": "19-11-2026"}, 422),
            ({"ticker": "NVDA", "trade_date": "2026-11-19", "analysts": ["hacker"]}, 422),
            ({"ticker": "NVDA", "trade_date": "2026-11-19", "analysts": []}, 422),
            ({"ticker": "", "trade_date": "2026-11-19"}, 422),
            ({"ticker": "NVDA", "trade_date": "2026-11-19", "portfolio": {"positions": "bad"}}, 422),
            ({"ticker": "NVDA", "trade_date": "2026-11-19", "portfolio": {"positions": [{"ticker": "NVDA", "quantity": "nope"}]}}, 422),
        ]
        for payload, expected_status in cases:
            response = client.post("/api/v1/analyses", json=payload, headers=HEADERS_A)
            assert response.status_code == expected_status, (payload, response.text)
            error = response.json()["error"]
            assert error["code"] in {"validation_error", "bad_request"}
            assert error["request_id"] == response.headers["X-Request-ID"]
            assert "Traceback" not in response.text
            assert "report_html" not in response.text

        no_body = client.post("/api/v1/analyses", headers=HEADERS_A)
        assert no_body.status_code == 422

        with_portfolio = client.post(
            "/api/v1/analyses",
            json={
                "ticker": "NVDA",
                "trade_date": "2026-11-19",
                "analysts": ["news", "news", "market"],
                "portfolio": {"cash": 1000, "currency": "USD", "positions": [{"ticker": "NVDA", "quantity": 1}]},
            },
            headers=HEADERS_A,
        )
        assert with_portfolio.status_code == 202
        assert with_portfolio.json()["analysts"] == ["news", "market"]


def test_body_size_limit_applies_to_content_length_and_chunked_bodies(tmp_path):
    with _client(tmp_path, overrides={"max_body_bytes": 512}) as (client, _app, _settings):
        big = '{"ticker":"NVDA","trade_date":"2026-11-19","pad":"' + "A" * 2000 + '"}'
        response = client.post("/api/v1/analyses", content=big, headers={**HEADERS_A, "Content-Type": "application/json"})
        assert response.status_code == 413
        assert response.json()["error"]["code"] == "payload_too_large"
        assert response.headers["X-Content-Type-Options"] == "nosniff"

        def chunks():
            yield b'{"ticker":"NVDA","trade_date":"2026-11-19","pad":"'
            yield b"B" * 1000
            yield b'"}'

        chunked = client.post(
            "/api/v1/analyses",
            content=chunks(),
            headers={**HEADERS_A, "Content-Type": "application/json"},
        )
        assert chunked.status_code == 413
        assert chunked.json()["error"]["code"] == "payload_too_large"


def test_rate_limit_returns_429_with_retry_after(tmp_path):
    with _client(tmp_path, overrides={"rate_limit_per_minute": 2}) as (client, app, _settings):
        wrong = client.get("/metrics", headers={"X-API-Key": "wrong-key-0123456789"})
        assert wrong.status_code == 401
        assert client.get("/metrics", headers=HEADERS_A).status_code == 200
        assert client.get("/metrics", headers=HEADERS_A).status_code == 200
        limited = client.get("/metrics", headers=HEADERS_A)
        assert limited.status_code == 429
        assert limited.json()["error"]["code"] == "rate_limited"
        assert int(limited.headers["Retry-After"]) >= 1
        events = [entry["event"] for entry in app.state.audit_log.read_entries()]
        assert "rate_limited" in events


def test_idempotency_replay_conflict_and_tenant_isolation(tmp_path):
    with _client(tmp_path, overrides={"api_keys": (KEY_A, KEY_B)}) as (client, _app, _settings):
        headers = {**HEADERS_A, "Idempotency-Key": "order-1"}
        first = client.post("/api/v1/analyses", json=VALID_BODY, headers=headers)
        assert first.status_code == 202
        job_id = first.json()["id"]

        replay = client.post("/api/v1/analyses", json=VALID_BODY, headers=headers)
        assert replay.status_code == 202
        assert replay.json()["id"] == job_id
        assert replay.headers["Idempotent-Replayed"] == "true"

        conflict = client.post(
            "/api/v1/analyses",
            json={"ticker": "AAPL", "trade_date": "2026-11-19"},
            headers=headers,
        )
        assert conflict.status_code == 409
        assert conflict.json()["error"]["code"] == "conflict"

        malformed = client.post(
            "/api/v1/analyses",
            json=VALID_BODY,
            headers={**HEADERS_A, "Idempotency-Key": "bad key!"},
        )
        assert malformed.status_code == 400

        _wait_job(client, job_id, HEADERS_A)
        other_view = client.get(f"/api/v1/analyses/{job_id}", headers=HEADERS_B)
        assert other_view.status_code == 404
        other_report = client.get(f"/api/v1/analyses/{job_id}/report", headers=HEADERS_B)
        assert other_report.status_code == 404

        other_create = client.post(
            "/api/v1/analyses",
            json={"ticker": "AAPL", "trade_date": "2026-11-19"},
            headers={**HEADERS_B, "Idempotency-Key": "order-1"},
        )
        assert other_create.status_code == 202
        assert other_create.json()["id"] != job_id
        assert other_create.headers["Idempotent-Replayed"] == "false"
        _wait_job(client, other_create.json()["id"], HEADERS_B)

        assert client.get("/api/v1/analyses/not-a-job-id", headers=HEADERS_A).status_code == 404
        assert client.get("/api/v1/analyses/" + "f" * 32, headers=HEADERS_A).status_code == 404


def test_pending_job_limit_returns_429(tmp_path):
    runner = BlockingRunner()
    with _client(
        tmp_path,
        overrides={"max_pending_jobs": 1},
        app_kwargs={"runner": runner},
    ) as (client, _app, _settings):
        try:
            first = client.post("/api/v1/analyses", json=VALID_BODY, headers=HEADERS_A)
            assert first.status_code == 202
            assert runner.started.wait(timeout=2)
            second = client.post("/api/v1/analyses", json={"ticker": "AAPL", "trade_date": "2026-11-19"}, headers=HEADERS_A)
            assert second.status_code == 429
            assert "pending" in second.json()["error"]["message"]
        finally:
            runner.release.set()
        completed = _wait_job(client, first.json()["id"], HEADERS_A)
        assert completed["status"] == "succeeded"


def test_report_not_ready_while_running(tmp_path):
    runner = BlockingRunner()
    with _client(tmp_path, app_kwargs={"runner": runner}) as (client, _app, _settings):
        try:
            created = client.post("/api/v1/analyses", json=VALID_BODY, headers=HEADERS_A)
            job_id = created.json()["id"]
            assert runner.started.wait(timeout=2)
            running = client.get(f"/api/v1/analyses/{job_id}", headers=HEADERS_A)
            assert running.json()["status"] == "running"
            early = client.get(f"/api/v1/analyses/{job_id}/report", headers=HEADERS_A)
            assert early.status_code == 409
            assert early.json()["error"]["code"] == "conflict"
        finally:
            runner.release.set()
        finished = _wait_job(client, job_id, HEADERS_A)
        assert finished["status"] == "succeeded"
        report = client.get(f"/api/v1/analyses/{job_id}/report", headers=HEADERS_A)
        assert report.status_code == 404  # BlockingRunner returns no report_html


def test_failed_job_hides_internal_details_and_secret(tmp_path):
    secret = "sk-proj-" + "Q" * 36
    runner = FailingRunner(f"provider error with {secret} and password=hunter2")
    with _client(tmp_path, app_kwargs={"runner": runner}) as (client, app, _settings):
        created = client.post("/api/v1/analyses", json=VALID_BODY, headers=HEADERS_A)
        job_id = created.json()["id"]
        finished = _wait_job(client, job_id, HEADERS_A)
        assert finished["status"] == "failed"
        assert finished["result"] is None
        assert finished["error"] == "analysis_failed"

        response = client.get(f"/api/v1/analyses/{job_id}", headers=HEADERS_A)
        assert secret not in response.text
        assert "hunter2" not in response.text
        assert "provider error" not in response.text
        report = client.get(f"/api/v1/analyses/{job_id}/report", headers=HEADERS_A)
        assert report.status_code == 409

        raw_audit = (tmp_path / "audit.jsonl").read_text(encoding="utf-8")
        assert secret not in raw_audit
        assert "hunter2" not in raw_audit
        assert "job_failed" in raw_audit
        assert app.state.audit_log.verify().valid is True


def test_guard_failure_is_surfaced_in_result_metrics_and_audit(tmp_path):
    with _client(tmp_path, app_kwargs={"runner": GuardFailureRunner()}) as (client, app, _settings):
        created = client.post("/api/v1/analyses", json=VALID_BODY, headers=HEADERS_A)
        job_id = created.json()["id"]
        finished = _wait_job(client, job_id, HEADERS_A)
        assert finished["status"] == "succeeded"
        assert finished["result"]["rating"] == "REVIEW"
        assert finished["result"]["guard_passed"] is False

        metrics = client.get("/metrics", headers=HEADERS_A)
        assert "tradingagents_api_guard_failures_total 1" in metrics.text
        entries = app.state.audit_log.read_entries()
        completed = [entry for entry in entries if entry["event"] == "job_completed"]
        assert completed[-1]["data"]["guard_passed"] is False
        assert completed[-1]["data"]["rating"] == "REVIEW"


def test_unhandled_errors_return_generic_500_with_headers(tmp_path):
    with _client(tmp_path, raise_server_exceptions=False) as (client, app, _settings):
        secret = "sk-ant-" + "S" * 36

        def boom(job_id, owner):
            raise RuntimeError(f"boom {secret}")

        app.state.store.view = boom
        response = client.get("/api/v1/analyses/" + "a" * 32, headers=HEADERS_A)
        assert response.status_code == 500
        payload = response.json()["error"]
        assert payload["code"] == "internal_error"
        assert payload["message"] == "internal server error"
        assert secret not in response.text
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert response.headers["Content-Security-Policy"].startswith("default-src 'none'")


def test_production_disables_docs_and_sets_hsts(tmp_path):
    with _client(tmp_path, overrides={"environment": "production"}) as (client, _app, _settings):
        assert client.get("/docs").status_code == 404
        assert client.get("/openapi.json").status_code == 404
        health = client.get("/healthz")
        assert "max-age=63072000" in health.headers["Strict-Transport-Security"]
    with _client(tmp_path, overrides={"environment": "development"}) as (client, _app, _settings):
        assert client.get("/docs").status_code == 200
        assert client.get("/openapi.json").status_code == 200
        assert "Strict-Transport-Security" not in client.get("/healthz").headers


def test_cors_allows_only_configured_origins(tmp_path):
    with _client(tmp_path, overrides={"cors_origins": ("https://app.example",)}) as (client, _app, _settings):
        allowed = client.get("/healthz", headers={"Origin": "https://app.example"})
        assert allowed.headers.get("Access-Control-Allow-Origin") == "https://app.example"
        denied = client.get("/healthz", headers={"Origin": "https://evil.example"})
        assert "Access-Control-Allow-Origin" not in denied.headers


def test_audit_tampering_makes_readiness_fail(tmp_path):
    with _client(tmp_path) as (client, _app, _settings):
        assert client.get("/readyz").status_code == 200
        path = tmp_path / "audit.jsonl"
        lines = path.read_text(encoding="utf-8").splitlines()
        lines[0] = lines[0].replace("service_started", "service_tampered")
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        ready = client.get("/readyz")
        assert ready.status_code == 503
        assert ready.json()["audit_ok"] is False


def test_demo_runner_is_deterministic_and_escapes_html():
    runner = DeterministicRunner()
    request = AnalysisRequest(ticker="NVDA", trade_date="2026-11-19")
    first = runner.run(request)
    second = runner.run(request)
    assert first == second
    assert first.rating == "Hold"
    assert first.guard_passed is True
    assert "NVDA" in first.report_html
    assert "<script" not in first.report_html


def test_audit_log_survives_restart_and_keeps_chaining(tmp_path):
    path = tmp_path / "audit.jsonl"
    first = AuditLog(path)
    first.append("one")
    second = AuditLog(path)
    second.append("two")
    verdict = second.verify()
    assert verdict.valid is True
    assert verdict.entries == 2
