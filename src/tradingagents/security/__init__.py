"""Deterministic security controls for the portfolio edition.

Plain code only: nothing in this package calls an LLM. The three modules cover
the untrusted-input boundary (``sanitize``), secret redaction (``redact``) and
tamper-evident auditing (``audit``).
"""

from tradingagents.security.audit import AuditLog, AuditVerification
from tradingagents.security.redact import contains_secret, redact, redact_mapping
from tradingagents.security.sanitize import (
    SanitizationResult,
    detect_injection,
    sanitize_untrusted_text,
)

__all__ = [
    "AuditLog",
    "AuditVerification",
    "SanitizationResult",
    "contains_secret",
    "detect_injection",
    "redact",
    "redact_mapping",
    "sanitize_untrusted_text",
]
