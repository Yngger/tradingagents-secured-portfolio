"""SEC-03: API service configuration with secure defaults.

There is no built-in default API key. In development a missing key still fails
startup: a service that silently authenticates nobody, or everybody, is worse
than one that refuses to start.
"""

from __future__ import annotations

import hashlib
import hmac
import os
from dataclasses import dataclass, field
from pathlib import Path

MIN_API_KEY_LENGTH = 16


@dataclass(frozen=True)
class ApiSettings:
    api_keys: tuple[str, ...]
    environment: str = "development"
    rate_limit_per_minute: int = 60
    max_body_bytes: int = 100_000
    max_pending_jobs: int = 32
    max_workers: int = 2
    max_stored_jobs: int = 500
    audit_log_path: Path | None = None
    allow_docs: bool | None = None
    cors_origins: tuple[str, ...] = ()
    demo_mode: bool = False
    _key_digests: tuple[bytes, ...] = field(init=False, repr=False, compare=False)
    _key_fingerprints: tuple[str, ...] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        cleaned = tuple(dict.fromkeys(key.strip() for key in self.api_keys if key.strip()))
        if not cleaned:
            raise ValueError("at least one API key is required (set TRADINGAGENTS_API_KEYS)")
        for key in cleaned:
            if len(key) < MIN_API_KEY_LENGTH:
                raise ValueError(f"API keys must be at least {MIN_API_KEY_LENGTH} characters")
            if any(ch.isspace() for ch in key):
                raise ValueError("API keys must not contain whitespace")
        object.__setattr__(self, "api_keys", cleaned)
        if self.rate_limit_per_minute < 1:
            raise ValueError("rate_limit_per_minute must be at least 1")
        if self.max_body_bytes < 128:
            raise ValueError("max_body_bytes must be at least 128")
        if self.max_pending_jobs < 1 or self.max_workers < 1 or self.max_stored_jobs < 1:
            raise ValueError("job limits must be positive")
        env = self.environment.strip().lower() or "development"
        object.__setattr__(self, "environment", env)
        if env == "production" and self.allow_docs is None:
            object.__setattr__(self, "allow_docs", False)
        elif self.allow_docs is None:
            object.__setattr__(self, "allow_docs", True)
        if "*" in self.cors_origins:
            raise ValueError("wildcard CORS origins are not permitted")
        digests = tuple(hashlib.sha256(k.encode("utf-8")).digest() for k in cleaned)
        fingerprints = tuple(hashlib.sha256(k.encode("utf-8")).hexdigest()[:16] for k in cleaned)
        object.__setattr__(self, "_key_digests", digests)
        object.__setattr__(self, "_key_fingerprints", fingerprints)

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    def authenticate(self, candidate: str | None) -> str | None:
        """Return the key fingerprint when ``candidate`` is valid, else ``None``.

        Every configured digest is compared, without an early exit, using
        ``hmac.compare_digest`` so timing does not reveal which prefix matched.
        """
        if not isinstance(candidate, str) or not candidate:
            return None
        candidate_digest = hashlib.sha256(candidate.encode("utf-8")).digest()
        matched: str | None = None
        for digest, fingerprint in zip(self._key_digests, self._key_fingerprints, strict=True):
            if hmac.compare_digest(candidate_digest, digest):
                matched = fingerprint
        return matched

    @classmethod
    def from_env(cls, environ: dict[str, str] | None = None) -> ApiSettings:
        env = os.environ if environ is None else environ
        raw_keys = env.get("TRADINGAGENTS_API_KEYS", "")
        keys = tuple(part.strip() for part in raw_keys.split(",") if part.strip())
        if not keys:
            raise RuntimeError(
                "TRADINGAGENTS_API_KEYS is not set. Provide one or more comma-separated keys "
                f"(each at least {MIN_API_KEY_LENGTH} characters)."
            )

        def _int(name: str, default: int) -> int:
            raw = env.get(name, "").strip()
            if not raw:
                return default
            try:
                return int(raw)
            except ValueError as exc:
                raise RuntimeError(f"{name} must be an integer") from exc

        def _bool(name: str, default: bool | None) -> bool | None:
            raw = env.get(name, "").strip().lower()
            if raw in {"1", "true", "yes", "on"}:
                return True
            if raw in {"0", "false", "no", "off"}:
                return False
            return default

        audit_raw = env.get("TRADINGAGENTS_AUDIT_LOG_PATH", "").strip()
        cors_raw = env.get("TRADINGAGENTS_CORS_ORIGINS", "").strip()
        return cls(
            api_keys=keys,
            environment=env.get("TRADINGAGENTS_ENV", "development"),
            rate_limit_per_minute=_int("TRADINGAGENTS_RATE_LIMIT_PER_MINUTE", 60),
            max_body_bytes=_int("TRADINGAGENTS_MAX_BODY_BYTES", 100_000),
            max_pending_jobs=_int("TRADINGAGENTS_MAX_PENDING_JOBS", 32),
            max_workers=_int("TRADINGAGENTS_API_WORKERS", 2),
            max_stored_jobs=_int("TRADINGAGENTS_MAX_STORED_JOBS", 500),
            audit_log_path=Path(audit_raw).expanduser() if audit_raw else None,
            allow_docs=_bool("TRADINGAGENTS_API_DOCS", None),
            cors_origins=tuple(o.strip() for o in cors_raw.split(",") if o.strip()),
            demo_mode=bool(_bool("TRADINGAGENTS_API_DEMO", False)),
        )
