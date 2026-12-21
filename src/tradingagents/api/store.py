"""Thread-safe, bounded in-memory job store with per-key idempotency."""

from __future__ import annotations

import threading
import uuid
from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, datetime

from tradingagents.api.schemas import (
    AnalysisRequest,
    AnalysisResult,
    JobStatus,
    JobView,
)


def _utc_now() -> datetime:
    return datetime.now(UTC)


class IdempotencyConflict(Exception):
    """Same idempotency key reused with a different request body."""


class TooManyPendingJobs(Exception):
    """The caller already has the maximum number of queued or running jobs."""


@dataclass
class RunnerResult:
    rating: str
    decision: str
    executive_summary: str | None = None
    guard_passed: bool | None = None
    usage: dict | None = None
    report_html: str | None = field(default=None, repr=False)


@dataclass
class JobRecord:
    id: str
    owner: str
    status: JobStatus
    request: AnalysisRequest
    request_fingerprint: str
    created_at: datetime
    updated_at: datetime
    result: RunnerResult | None = None
    error: str | None = None


class JobStore:
    def __init__(self, *, max_pending_per_owner: int = 32, max_stored_jobs: int = 500):
        self._lock = threading.Lock()
        self._jobs: dict[str, JobRecord] = {}
        self._order: deque[str] = deque()
        self._idempotency: dict[tuple[str, str], tuple[str, str]] = {}
        self._max_pending = max_pending_per_owner
        self._max_stored = max_stored_jobs

    def create(
        self,
        *,
        owner: str,
        request: AnalysisRequest,
        idempotency_key: str | None,
    ) -> tuple[JobView, bool]:
        fingerprint = request.model_dump_json()
        with self._lock:
            if idempotency_key:
                existing = self._idempotency.get((owner, idempotency_key))
                if existing is not None:
                    existing_fp, job_id = existing
                    if existing_fp != fingerprint:
                        raise IdempotencyConflict
                    job = self._jobs.get(job_id)
                    if job is not None:
                        return self._view_locked(job), True
            pending = sum(
                1
                for job in self._jobs.values()
                if job.owner == owner and job.status in (JobStatus.queued, JobStatus.running)
            )
            if pending >= self._max_pending:
                raise TooManyPendingJobs
            now = _utc_now()
            job_id = uuid.uuid4().hex
            job = JobRecord(
                id=job_id,
                owner=owner,
                status=JobStatus.queued,
                request=request,
                request_fingerprint=fingerprint,
                created_at=now,
                updated_at=now,
            )
            self._jobs[job_id] = job
            self._order.append(job_id)
            if idempotency_key:
                self._idempotency[(owner, idempotency_key)] = (fingerprint, job_id)
            self._evict_locked()
            return self._view_locked(job), False

    def _evict_locked(self) -> None:
        while len(self._jobs) > self._max_stored and self._order:
            candidate_id = self._order[0]
            candidate = self._jobs.get(candidate_id)
            if candidate is not None and candidate.status in (JobStatus.queued, JobStatus.running):
                break
            self._order.popleft()
            if candidate is not None:
                del self._jobs[candidate_id]
                stale_keys = [
                    key
                    for key, (_fp, job_id) in self._idempotency.items()
                    if job_id == candidate_id
                ]
                for key in stale_keys:
                    del self._idempotency[key]

    def _view_locked(self, job: JobRecord) -> JobView:
        result = None
        if job.result is not None:
            result = AnalysisResult(
                rating=job.result.rating,
                decision=job.result.decision,
                executive_summary=job.result.executive_summary,
                guard_passed=job.result.guard_passed,
                usage=job.result.usage,
            )
        return JobView(
            id=job.id,
            status=job.status,
            ticker=job.request.ticker,
            trade_date=job.request.trade_date,
            analysts=list(job.request.analysts),
            created_at=job.created_at,
            updated_at=job.updated_at,
            result=result,
            error=job.error,
        )

    def view(self, job_id: str, owner: str) -> JobView | None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.owner != owner:
                return None
            return self._view_locked(job)

    def report(self, job_id: str, owner: str) -> tuple[JobView, str | None] | None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.owner != owner:
                return None
            html = job.result.report_html if job.result is not None else None
            return self._view_locked(job), html

    def mark_running(self, job_id: str) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is not None and job.status == JobStatus.queued:
                job.status = JobStatus.running
                job.updated_at = _utc_now()

    def complete(self, job_id: str, result: RunnerResult) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is not None:
                job.status = JobStatus.succeeded
                job.result = result
                job.error = None
                job.updated_at = _utc_now()

    def fail(self, job_id: str, error: str) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is not None:
                job.status = JobStatus.failed
                job.error = error
                job.updated_at = _utc_now()
