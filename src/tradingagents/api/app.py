"""SEC-03: HTTP API for ticker analysis, hardened by default.

Security properties enforced here (see ``docs/security/threat-model.md``):

* every analysis and metrics route requires an API key, compared in constant time;
  keys are never logged and are stored only as SHA-256 digests/fingerprints;
* requests are rate-limited per key and the number of pending jobs per key is bounded;
* request bodies are capped before parsing; chunked bodies are counted, not trusted;
* security headers (CSP, nosniff, no-referrer, frame denial, no-store) are set on
  every response, including errors;
* error bodies never echo stack traces or secrets; validation details are trimmed;
* audit events are written to a hash-chained log with secrets redacted;
* jobs are scoped to the key that created them, so another key cannot read them;
* HTML reports are served sandboxed with a strict CSP.

The default runner is the real ``TradingAgentsGraph``. Pass ``demo_mode`` or
inject a runner for deterministic, network-free runs.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
import uuid
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse
from pydantic import ValidationError
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException as StarletteHTTPException

from tradingagents import __version__
from tradingagents.api.config import ApiSettings
from tradingagents.api.metrics import Metrics
from tradingagents.api.runner import AnalysisRunner, build_runner
from tradingagents.api.schemas import AnalysisRequest, JobStatus
from tradingagents.api.store import IdempotencyConflict, JobStore, RunnerResult, TooManyPendingJobs
from tradingagents.portfolio import PortfolioContext
from tradingagents.security.audit import AuditLog
from tradingagents.security.redact import redact

logger = logging.getLogger("tradingagents.api")

_JOB_ID_RE = re.compile(r"^[0-9a-f]{32}$")
_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_IDEMPOTENCY_KEY_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")

_SECURITY_HEADERS: tuple[tuple[str, str], ...] = (
    ("X-Content-Type-Options", "nosniff"),
    ("X-Frame-Options", "DENY"),
    ("Referrer-Policy", "no-referrer"),
    ("Permissions-Policy", "accelerometer=(), camera=(), geolocation=(), microphone=()"),
    ("Cross-Origin-Opener-Policy", "same-origin"),
    ("Cache-Control", "no-store"),
    ("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'"),
)

_REPORT_CSP = (
    "default-src 'none'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; "
    "form-action 'none'; frame-ancestors 'none'; sandbox"
)


@dataclass(frozen=True)
class Principal:
    fingerprint: str
    request_id: str


class _RateLimiter:
    """Sliding-window limiter keyed by API-key fingerprint."""

    def __init__(self, limit_per_minute: int, window_seconds: float = 60.0):
        self._limit = limit_per_minute
        self._window = window_seconds
        self._events: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def check(self, key: str, now: float | None = None) -> tuple[bool, int]:
        moment = time.monotonic() if now is None else now
        with self._lock:
            events = self._events.setdefault(key, deque())
            cutoff = moment - self._window
            while events and events[0] <= cutoff:
                events.popleft()
            if len(events) >= self._limit:
                retry = max(1, int(self._window - (moment - events[0])) + 1)
                return False, retry
            events.append(moment)
            return True, 0


def _request_id_from(scope: dict) -> str:
    for raw_name, raw_value in scope.get("headers", []):
        if raw_name.lower() == b"x-request-id":
            candidate = raw_value.decode("latin-1")
            if _REQUEST_ID_RE.fullmatch(candidate):
                return candidate
            break
    return uuid.uuid4().hex


def _clean_headers(request_id: str, extra: list[tuple[str, str]] | None = None) -> list[tuple[bytes, bytes]]:
    headers: dict[str, str] = {
        "X-Request-ID": request_id,
        "Content-Type": "application/json; charset=utf-8",
    }
    for name, value in _SECURITY_HEADERS:
        headers[name] = value
    for name, value in extra or []:
        headers[name] = value
    return [(k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in headers.items()]


class SecurityMiddleware:
    """Request IDs, bounded request bodies, security headers and request counts."""

    def __init__(self, app, *, metrics: Metrics, max_body_bytes: int, hsts: bool = False):
        self.app = app
        self.metrics = metrics
        self.max_body_bytes = max_body_bytes
        self.hsts = hsts

    async def _reject(self, send, status: int, code: str, message: str, request_id: str) -> None:
        body = json.dumps(
            {"error": {"code": code, "message": message, "request_id": request_id}}
        ).encode("utf-8")
        extra = [("Content-Length", str(len(body)))]
        if self.hsts:
            extra.append(("Strict-Transport-Security", "max-age=63072000; includeSubDomains"))
        if status == 413:
            self.metrics.inc("requests_rejected_body_too_large_total")
        await send({"type": "http.response.start", "status": status, "headers": _clean_headers(request_id, extra)})
        await send({"type": "http.response.body", "body": body, "more_body": False})

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = _request_id_from(scope)
        state = scope.setdefault("state", {})
        state["request_id"] = request_id
        headers_in = {
            key.decode("latin-1").lower(): value.decode("latin-1")
            for key, value in scope.get("headers", [])
        }

        content_length_raw = headers_in.get("content-length")
        if content_length_raw is not None:
            try:
                content_length = int(content_length_raw)
            except ValueError:
                content_length = -1
            if content_length < 0:
                await self._reject(send, 400, "invalid_content_length", "invalid Content-Length header", request_id)
                return
            if content_length > self.max_body_bytes:
                await self._reject(send, 413, "payload_too_large", "request body exceeds the configured limit", request_id)
                return

        body = b""
        replay = False
        if scope.get("method") in {"POST", "PUT", "PATCH"}:
            chunks: list[bytes] = []
            total = 0
            more_body = True
            while more_body:
                message = await receive()
                if message["type"] == "http.disconnect":
                    break
                chunk = message.get("body", b"")
                total += len(chunk)
                if total > self.max_body_bytes:
                    await self._reject(send, 413, "payload_too_large", "request body exceeds the configured limit", request_id)
                    return
                chunks.append(chunk)
                more_body = bool(message.get("more_body", False))
            body = b"".join(chunks)
            replay = True
            sent_body = False

            async def receive_override():
                nonlocal sent_body
                if not sent_body:
                    sent_body = True
                    return {"type": "http.request", "body": body, "more_body": False}
                return {"type": "http.disconnect"}

            inner_receive = receive_override
        else:
            inner_receive = receive

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                mutable = MutableHeaders(scope=message)
                mutable.setdefault("X-Request-ID", request_id)
                for name, value in _SECURITY_HEADERS:
                    mutable.setdefault(name, value)
                if self.hsts:
                    mutable.setdefault("Strict-Transport-Security", "max-age=63072000; includeSubDomains")
            await send(message)

        started = time.perf_counter()
        response_started = False
        original_send_wrapper = send_wrapper

        async def tracking_send(message):
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await original_send_wrapper(message)

        try:
            await self.app(scope, inner_receive, tracking_send)
        except Exception as exc:
            logger.error(
                "unhandled error on %s: %s",
                scope.get("path", ""),
                redact(f"{type(exc).__name__}: {exc}")[:500],
            )
            if not response_started:
                await self._reject(
                    send, 500, "internal_error", "internal server error", request_id
                )
        finally:
            self.metrics.inc("http_requests_total")
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            self.metrics.inc("http_request_duration_ms_total", elapsed_ms)
            if replay:
                logger.debug("buffered %d byte request body for %s", len(body), scope.get("path"))


def _get_request_id(request: Request) -> str:
    return getattr(request.state, "request_id", "") or uuid.uuid4().hex


def _job_id_or_404(job_id: str) -> str:
    if not _JOB_ID_RE.fullmatch(job_id):
        raise HTTPException(status_code=404, detail="analysis not found")
    return job_id


def create_app(
    settings: ApiSettings | None = None,
    *,
    runner: AnalysisRunner | None = None,
    store: JobStore | None = None,
    audit: AuditLog | None = None,
    executor: ThreadPoolExecutor | None = None,
) -> FastAPI:
    settings = settings or ApiSettings.from_env()
    runner = runner or build_runner(settings.demo_mode)
    store = store or JobStore(
        max_pending_per_owner=settings.max_pending_jobs,
        max_stored_jobs=settings.max_stored_jobs,
    )
    audit_log = audit if audit is not None else (
        AuditLog(settings.audit_log_path) if settings.audit_log_path else None
    )
    metrics = Metrics()
    limiter = _RateLimiter(settings.rate_limit_per_minute)
    own_executor = executor is None
    pool = executor or ThreadPoolExecutor(
        max_workers=settings.max_workers, thread_name_prefix="tradingagents-api"
    )

    def record_audit(event: str, *, actor: str = "system", data: dict | None = None) -> None:
        if audit_log is None:
            return
        try:
            audit_log.append(event, actor=actor, data=data)
        except Exception:  # audit failure must not crash a request, but must be visible
            logger.exception("audit log append failed for event %s", event)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        record_audit(
            "service_started",
            data={"environment": settings.environment, "demo_mode": settings.demo_mode},
        )
        try:
            yield
        finally:
            if own_executor:
                pool.shutdown(wait=True)
            record_audit("service_stopped")

    app = FastAPI(
        title="TradingAgents Secure API",
        version=__version__,
        description="Authenticated, rate-limited analysis API in front of the multi-agent graph.",
        docs_url="/docs" if settings.allow_docs else None,
        redoc_url=None,
        openapi_url="/openapi.json" if settings.allow_docs else None,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.metrics = metrics
    app.state.store = store
    app.state.executor = pool
    app.state.audit_log = audit_log

    def require_principal(request: Request) -> Principal:
        request_id = _get_request_id(request)
        candidate = request.headers.get("x-api-key")
        fingerprint = settings.authenticate(candidate)
        if fingerprint is None:
            metrics.inc("auth_failures_total")
            record_audit(
                "auth_failed",
                actor="anonymous",
                data={
                    "request_id": request_id,
                    "path": request.url.path,
                    "reason": "missing_key" if not candidate else "invalid_key",
                },
            )
            raise HTTPException(
                status_code=401,
                detail="missing or invalid API key",
                headers={"WWW-Authenticate": 'ApiKey realm="tradingagents"'},
            )
        allowed, retry_after = limiter.check(fingerprint)
        if not allowed:
            metrics.inc("rate_limited_total")
            record_audit(
                "rate_limited",
                actor=fingerprint,
                data={"request_id": request_id, "path": request.url.path},
            )
            raise HTTPException(
                status_code=429,
                detail="rate limit exceeded",
                headers={"Retry-After": str(retry_after)},
            )
        return Principal(fingerprint=fingerprint, request_id=request_id)

    def execute_job(job_id: str, owner: str, request: AnalysisRequest, request_id: str) -> None:
        store.mark_running(job_id)
        record_audit(
            "job_started",
            actor=owner,
            data={"job_id": job_id, "request_id": request_id},
        )
        try:
            result: RunnerResult = runner.run(request)
            store.complete(job_id, result)
            metrics.inc("jobs_succeeded_total")
            if result.guard_passed is False:
                metrics.inc("guard_failures_total")
            record_audit(
                "job_completed",
                actor=owner,
                data={
                    "job_id": job_id,
                    "request_id": request_id,
                    "rating": result.rating,
                    "guard_passed": result.guard_passed,
                },
            )
        except Exception as exc:
            metrics.inc("jobs_failed_total")
            record_audit(
                "job_failed",
                actor=owner,
                data={
                    "job_id": job_id,
                    "request_id": request_id,
                    "error_type": type(exc).__name__,
                },
            )
            logger.error(
                "analysis job %s failed: %s",
                job_id,
                redact(f"{type(exc).__name__}: {exc}")[:500],
            )
            store.fail(job_id, "analysis_failed")

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(request: Request, exc: StarletteHTTPException):
        request_id = _get_request_id(request)
        codes = {
            400: "bad_request",
            401: "unauthorized",
            403: "forbidden",
            404: "not_found",
            409: "conflict",
            413: "payload_too_large",
            422: "validation_error",
            429: "rate_limited",
        }
        detail = exc.detail if isinstance(exc.detail, str) else "request failed"
        headers = dict(exc.headers or {})
        headers["X-Request-ID"] = request_id
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {
                    "code": codes.get(exc.status_code, "http_error"),
                    "message": detail[:200],
                    "request_id": request_id,
                }
            },
            headers=headers,
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError):
        request_id = _get_request_id(request)
        details = []
        for err in exc.errors()[:10]:
            loc = ".".join(str(part) for part in err.get("loc", ()))
            details.append(
                {
                    "loc": loc[:80],
                    "type": str(err.get("type", "validation_error"))[:80],
                    "msg": str(err.get("msg", "invalid value"))[:200],
                }
            )
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "validation_error",
                    "message": "request validation failed",
                    "details": details,
                    "request_id": request_id,
                }
            },
            headers={"X-Request-ID": request_id},
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception):
        request_id = _get_request_id(request)
        logger.error(
            "unhandled error on %s: %s",
            request.url.path,
            redact(f"{type(exc).__name__}: {exc}")[:500],
        )
        return JSONResponse(
            status_code=500,
            content={
                "error": {
                    "code": "internal_error",
                    "message": "internal server error",
                    "request_id": request_id,
                }
            },
            headers={"X-Request-ID": request_id},
        )

    @app.get("/healthz", tags=["system"])
    def healthz() -> dict:
        return {"status": "ok", "service": "tradingagents-api", "version": __version__}

    @app.get("/readyz", tags=["system"])
    def readyz() -> JSONResponse:
        audit_ok = True
        if audit_log is not None:
            audit_ok = audit_log.verify().valid
        status = 200 if audit_ok else 503
        return JSONResponse(
            status_code=status,
            content={"status": "ready" if audit_ok else "degraded", "audit_ok": audit_ok},
        )

    @app.get("/metrics", tags=["system"])
    def metrics_endpoint(principal: Principal = Depends(require_principal)) -> PlainTextResponse:
        return PlainTextResponse(
            metrics.render_prometheus(),
            media_type="text/plain; version=0.0.4; charset=utf-8",
            headers={"X-Request-ID": principal.request_id},
        )

    @app.post("/api/v1/analyses", status_code=202, tags=["analyses"])
    def create_analysis(
        request: Request,
        payload: AnalysisRequest,
        principal: Principal = Depends(require_principal),
    ) -> JSONResponse:
        idempotency_key = request.headers.get("idempotency-key")
        if idempotency_key is not None and not _IDEMPOTENCY_KEY_RE.fullmatch(idempotency_key):
            raise HTTPException(status_code=400, detail="invalid Idempotency-Key header")
        if payload.portfolio is not None:
            try:
                PortfolioContext.model_validate(payload.portfolio)
            except ValidationError as exc:
                raise HTTPException(status_code=422, detail="invalid portfolio context") from exc

        try:
            view, replayed = store.create(
                owner=principal.fingerprint,
                request=payload,
                idempotency_key=idempotency_key,
            )
        except IdempotencyConflict as exc:
            raise HTTPException(
                status_code=409,
                detail="Idempotency-Key was already used with a different request",
            ) from exc
        except TooManyPendingJobs as exc:
            raise HTTPException(
                status_code=429,
                detail="too many pending analyses for this API key",
                headers={"Retry-After": "1"},
            ) from exc

        if not replayed:
            metrics.inc("jobs_created_total")
            record_audit(
                "job_queued",
                actor=principal.fingerprint,
                data={
                    "job_id": view.id,
                    "request_id": principal.request_id,
                    "ticker": view.ticker,
                    "trade_date": view.trade_date,
                    "analysts": view.analysts,
                    "idempotency_key_used": idempotency_key is not None,
                },
            )
            pool.submit(execute_job, view.id, principal.fingerprint, payload, principal.request_id)

        return JSONResponse(
            status_code=202,
            content=view.model_dump(mode="json"),
            headers={
                "Location": f"/api/v1/analyses/{view.id}",
                "Idempotent-Replayed": "true" if replayed else "false",
                "X-Request-ID": principal.request_id,
            },
        )

    @app.get("/api/v1/analyses/{job_id}", tags=["analyses"])
    def get_analysis(
        job_id: str,
        principal: Principal = Depends(require_principal),
    ) -> JSONResponse:
        view = store.view(_job_id_or_404(job_id), principal.fingerprint)
        if view is None:
            raise HTTPException(status_code=404, detail="analysis not found")
        return JSONResponse(
            content=view.model_dump(mode="json"),
            headers={"X-Request-ID": principal.request_id},
        )

    @app.get("/api/v1/analyses/{job_id}/report", tags=["analyses"])
    def get_report(
        job_id: str,
        principal: Principal = Depends(require_principal),
    ) -> HTMLResponse:
        found = store.report(_job_id_or_404(job_id), principal.fingerprint)
        if found is None:
            raise HTTPException(status_code=404, detail="analysis not found")
        view, report_html = found
        if view.status in (JobStatus.queued, JobStatus.running):
            raise HTTPException(status_code=409, detail="report is not ready yet")
        if view.status == JobStatus.failed:
            raise HTTPException(status_code=409, detail="report unavailable: analysis failed")
        if not report_html:
            raise HTTPException(status_code=404, detail="no report available for this analysis")
        return HTMLResponse(
            content=report_html,
            headers={
                "Content-Security-Policy": _REPORT_CSP,
                "X-Request-ID": principal.request_id,
            },
        )

    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(settings.cors_origins),
            allow_methods=["GET", "POST"],
            allow_headers=["X-API-Key", "Content-Type", "Idempotency-Key", "X-Request-ID"],
            allow_credentials=False,
            max_age=600,
        )
    app.add_middleware(
        SecurityMiddleware,
        metrics=metrics,
        max_body_bytes=settings.max_body_bytes,
        hsts=settings.is_production,
    )
    return app


def default_report_path() -> Path:  # pragma: no cover - convenience for callers
    return Path.cwd() / "complete_report.html"
