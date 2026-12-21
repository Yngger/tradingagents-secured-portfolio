"""SEC-02: deterministic secret redaction for logs, errors, reports and audits.

The project must never persist credentials. This module finds common token
formats and sensitive key/value assignments and replaces them with
``[REDACTED]``. It is deliberately conservative: a redacted value cannot be
recovered, while a missed secret is a leak, so matching errs toward over-redaction
for high-confidence credential shapes.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

REDACTED = "[REDACTED]"

_PLACEHOLDERS = frozenset({
    "", "none", "null", "changeme", "change-me", "your-key", "your_key",
    "your-api-key", "example", "placeholder", "redacted",
})

# High-confidence token shapes. Each entry is (kind, compiled pattern).
_TOKEN_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "private_key",
        re.compile(
            r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----",
            re.DOTALL,
        ),
    ),
    ("openai_or_anthropic_key", re.compile(r"(?<![A-Za-z0-9])sk-(?:proj-|ant-)?[A-Za-z0-9_-]{20,}")),
    ("google_api_key", re.compile(r"(?<![A-Za-z0-9])AIza[0-9A-Za-z_-]{35}(?![A-Za-z0-9])")),
    ("aws_access_key", re.compile(r"(?<![A-Za-z0-9])(?:AKIA|ASIA)[0-9A-Z]{16}(?![A-Za-z0-9])")),
    ("github_token", re.compile(r"(?<![A-Za-z0-9])(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{20,})")),
    ("slack_token", re.compile(r"(?<![A-Za-z0-9])xox[baprs]-[A-Za-z0-9-]{10,}")),
    ("huggingface_token", re.compile(r"(?<![A-Za-z0-9])hf_[A-Za-z0-9]{20,}")),
    ("stripe_key", re.compile(r"(?<![A-Za-z0-9])[sr]k_(?:live|test)_[A-Za-z0-9]{16,}")),
    ("jwt", re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}")),
    ("bearer_token", re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{16,}")),
    ("url_credentials", re.compile(r"(https?://[^/\s:@]+:)([^/\s@]+)(@)")),
)

_SENSITIVE_ASSIGNMENT_RE = re.compile(
    r"(?i)\b(api[_-]?key|access[_-]?key|secret(?:[_-]?key)?|client[_-]?secret|"
    r"access[_-]?token|auth[_-]?token|refresh[_-]?token|password|passwd|pwd)"
    r"(\s*[:=]\s*)([\"']?)([^\s\"',;}{]{6,})\3"
)
_ENV_LINE_RE = re.compile(r"(?m)^([A-Z][A-Z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD|PASSWD|PWD))=(.+)$")
_SENSITIVE_KEYS = frozenset({
    "authorization", "x-api-key", "api_key", "apikey", "access_token", "refresh_token",
    "auth_token", "token", "password", "passwd", "secret", "client_secret",
    "private_key", "cookie", "set-cookie",
})


def _is_placeholder(value: str) -> bool:
    candidate = value.strip().strip("\"'").strip()
    lowered = candidate.lower()
    if lowered in _PLACEHOLDERS:
        return True
    if candidate.startswith(("<", "${", "$(", "{{", "[")) and candidate.endswith((">", "}", ")", "]")):
        return True
    if lowered.startswith(("your_", "your-", "example", "placeholder", "changeme")):
        return True
    return set(candidate) <= {"*", "x", "X", "-", "_", "."}


def _redact_token_patterns(text: str) -> str:
    for kind, pattern in _TOKEN_PATTERNS:
        if kind == "url_credentials":
            text = pattern.sub(lambda m: f"{m.group(1)}{REDACTED}{m.group(3)}", text)
        else:
            text = pattern.sub(REDACTED, text)
    return text


def _redact_assignment(match: re.Match[str]) -> str:
    value = match.group(4)
    if _is_placeholder(value):
        return match.group(0)
    return f"{match.group(1)}{match.group(2)}{match.group(3)}{REDACTED}{match.group(3)}"


def redact(text: str) -> str:
    """Return ``text`` with recognised secrets replaced by ``[REDACTED]``."""
    if not isinstance(text, str) or not text:
        return text
    cleaned = _redact_token_patterns(text)
    cleaned = _SENSITIVE_ASSIGNMENT_RE.sub(_redact_assignment, cleaned)

    def repl_env(m: re.Match[str]) -> str:
        raw_value = m.group(2).strip()
        if _is_placeholder(raw_value):
            return m.group(0)
        return f"{m.group(1)}={REDACTED}"

    return _ENV_LINE_RE.sub(repl_env, cleaned)


def find_secret_kinds(
    text: str,
    *,
    include_assignments: bool = True,
    include_env: bool = True,
) -> tuple[str, ...]:
    """Kinds of secrets detected in ``text``; never returns the secret value.

    ``include_assignments`` / ``include_env`` let a source-code scanner focus on
    high-confidence token shapes and avoid flagging benign code such as
    ``api_key = settings.key``.
    """
    if not isinstance(text, str) or not text:
        return ()
    kinds: list[str] = []
    for kind, pattern in _TOKEN_PATTERNS:
        if pattern.search(text):
            kinds.append(kind)
    if include_assignments:
        for match in _SENSITIVE_ASSIGNMENT_RE.finditer(text):
            if not _is_placeholder(match.group(4)) and "sensitive_assignment" not in kinds:
                kinds.append("sensitive_assignment")
    if include_env:
        for match in _ENV_LINE_RE.finditer(text):
            if not _is_placeholder(match.group(2)) and "env_assignment" not in kinds:
                kinds.append("env_assignment")
    return tuple(kinds)


def contains_secret(text: str) -> bool:
    """Whether any recognised secret shape is present in ``text``."""
    return bool(find_secret_kinds(text))


def redact_mapping(value: Any, *, _depth: int = 0) -> Any:
    """Recursively redact strings in a JSON-like structure.

    Values under sensitive keys are redacted wholesale, even when their shape
    is not a known token, because the key name itself is evidence of sensitivity.
    """
    if _depth > 20:
        return REDACTED
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, Mapping):
        result = {}
        for key, item in value.items():
            key_text = redact(key) if isinstance(key, str) else key
            if isinstance(key, str) and key.lower() in _SENSITIVE_KEYS and item:
                result[key_text] = REDACTED
            else:
                result[key_text] = redact_mapping(item, _depth=_depth + 1)
        return result
    if isinstance(value, (list, tuple)):
        return [redact_mapping(item, _depth=_depth + 1) for item in value]
    return value
