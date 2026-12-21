"""SEC-02 tests: secret redaction for logs, errors, reports and audit records."""
# secret-scan: ignore-file (contains synthetic fixtures, never real credentials)

from __future__ import annotations

import pytest

from tradingagents.security.redact import (
    REDACTED,
    contains_secret,
    find_secret_kinds,
    redact,
    redact_mapping,
)

SECRETS = {
    "openai": "sk-proj-" + "AbCdEfGhIjKlMnOpQrStUvWxYz0123456789",
    "anthropic": "sk-ant-api03-" + "Z" * 40,
    "google": "AIza" + "SyA1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q",
    "aws": "AKIA" + "IOSFODNN7EXAMPLE",
    "github": "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8",
    "slack": "xoxb-1234567890-abcdefghijk",
    "jwt": "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U",
}


@pytest.mark.parametrize("name,secret", SECRETS.items())
def test_known_token_shapes_are_redacted(name, secret):
    text = f"debug value: {secret} end"
    cleaned = redact(text)
    assert secret not in cleaned
    assert REDACTED in cleaned
    assert contains_secret(text)
    assert find_secret_kinds(text)


def test_bearer_header_is_redacted():
    token = "A" * 32
    cleaned = redact(f"Authorization: Bearer {token}")
    assert token not in cleaned
    assert REDACTED in cleaned


def test_url_credentials_are_redacted():
    url = "https://alice:hunter2@example.com/path"
    cleaned = redact(url)
    assert "hunter2" not in cleaned
    assert "alice" in cleaned
    assert "@example.com/path" in cleaned


def test_private_key_block_is_redacted():
    block = "-----BEGIN RSA PRIVATE KEY-----\nMIIEow\n-----END RSA PRIVATE KEY-----"
    assert redact(block) == REDACTED


def test_assignment_and_env_line_are_redacted():
    text = (
        "DEEPSEEK_API_KEY=sk-live-0123456789abcdef0123456789abcdef\n"
        'password = "correct-horse-battery-staple"\n'
        "api_key: abcdef1234567890"
    )
    cleaned = redact(text)
    assert "sk-live-0123456789abcdef0123456789abcdef" not in cleaned
    assert "correct-horse-battery-staple" not in cleaned
    assert "abcdef1234567890" not in cleaned
    assert cleaned.count(REDACTED) >= 3
    assert "DEEPSEEK_API_KEY=" in cleaned


def test_placeholders_are_not_redacted():
    text = (
        "DEEPSEEK_API_KEY=your_deepseek_key_here\n"
        "OPENAI_API_KEY=${OPENAI_API_KEY}\n"
        "password=<redacted>\n"
        "api_key: changeme\n"
    )
    assert redact(text) == text
    assert contains_secret(text) is False


def test_benign_text_is_unchanged():
    text = "Revenue grew 12% year over year. The token count was 1,200."
    assert redact(text) == text
    assert contains_secret(text) is False


def test_redact_mapping_handles_nested_structures_and_sensitive_keys():
    payload = {
        "authorization": "anything at all",
        "nested": {"note": f"use {SECRETS['openai']}", "count": 3},
        "items": ["ok", f"Bearer {'B' * 24}"],
        "api_key": "short",
        "empty_header": "",
    }
    cleaned = redact_mapping(payload)
    assert cleaned["authorization"] == REDACTED
    assert cleaned["api_key"] == REDACTED
    assert cleaned["empty_header"] == ""
    assert SECRETS["openai"] not in cleaned["nested"]["note"]
    assert cleaned["nested"]["count"] == 3
    assert cleaned["items"][0] == "ok"
    assert "B" * 24 not in cleaned["items"][1]


def test_redact_mapping_terminates_on_deep_nesting():
    value: dict = {}
    cursor = value
    for _ in range(30):
        cursor["next"] = {}
        cursor = cursor["next"]
    assert isinstance(redact_mapping(value), dict)


def test_non_string_values_are_returned_unchanged():
    assert redact(None) is None  # type: ignore[arg-type]
    assert redact(123) == 123  # type: ignore[arg-type]
    assert redact("") == ""
    assert contains_secret("") is False
