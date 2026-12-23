"""Repository secret scan for CI.

Walks text files in the working tree and fails when a high-confidence credential
shape is found. Test fixtures that intentionally contain synthetic tokens opt out
with ``secret-scan: ignore-file`` in their first 20 lines. Only the kind and
location are printed; the matched value is never echoed.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {
    ".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache",
    ".ruff_cache", ".mypy_cache", "htmlcov", "dist", "build", "results",
    ".deepeval", "tradingagents_data",
}
IGNORE_MARKER = "secret-scan: ignore-file"
MAX_BYTES = 2_000_000

# Import the project's own high-confidence patterns so scanner and runtime agree.
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))
from tradingagents.security.redact import find_secret_kinds  # noqa: E402


def _is_binary(data: bytes) -> bool:
    return b"\x00" in data[:4096]


SKIP_FILES = {".env"}


def _skip_file(path: Path) -> bool:
    """Local secret files are never committed or scanned; examples still are."""
    name = path.name
    return name in SKIP_FILES or (name.startswith(".env.") and not name.endswith(".example"))


def scan_file(path: Path) -> list[tuple[int, tuple[str, ...]]]:
    if _skip_file(path):
        return []
    try:
        raw = path.read_bytes()
    except OSError:
        return []
    if not raw or len(raw) > MAX_BYTES or _is_binary(raw):
        return []
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return []
    if IGNORE_MARKER in "\n".join(text.splitlines()[:20]):
        return []
    findings: list[tuple[int, tuple[str, ...]]] = []
    for number, line in enumerate(text.splitlines(), start=1):
        if "secret-scan: ignore-line" in line:
            continue
        kinds = find_secret_kinds(line, include_assignments=False)
        if kinds:
            findings.append((number, kinds))
    return findings


def main() -> int:
    findings = 0
    for path in sorted(ROOT.rglob("*")):
        if not path.is_file() or any(part in SKIP_DIRS for part in path.relative_to(ROOT).parts):
            continue
        for line_number, kinds in scan_file(path):
            findings += 1
            rel = path.relative_to(ROOT)
            print(f"{rel}:{line_number}: possible secret ({', '.join(kinds)})")
    if findings:
        print(f"FAIL: secret scan found {findings} possible credential(s).")
        return 1
    print("OK: secret scan found no credentials.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
