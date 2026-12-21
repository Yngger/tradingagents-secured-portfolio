"""Run pip-audit and surface findings as CI annotations plus a readable summary.

GitHub Actions exposes check-run annotations through the API even when job logs
require authentication, so this wrapper turns every vulnerability (or audit
error) into an ``::error`` annotation and exits non-zero on findings.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys


def _escape(message: str) -> str:
    return (
        message.replace("%", "%25")
        .replace("\r", "%0D")
        .replace("\n", "%0A")
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--path", help="audit only this installation path (local runs)")
    args = parser.parse_args(argv)

    command = [sys.executable, "-m", "pip_audit", "--skip-editable", "-f", "json"]
    if args.path:
        command += ["--path", args.path]
    completed = subprocess.run(command, capture_output=True, text=True, check=False)

    try:
        report = json.loads(completed.stdout) if completed.stdout.strip() else {}
    except json.JSONDecodeError:
        report = {}

    if not report:
        detail = (completed.stderr or completed.stdout or "no output").strip()[:1000]
        print(f"::error title=pip-audit failed::{_escape(detail)}")
        print(f"pip-audit could not produce a JSON report: {detail}")
        return 1

    findings: list[str] = []
    for dependency in report.get("dependencies", []):
        name = dependency.get("name", "?")
        version = dependency.get("version", "?")
        for vuln in dependency.get("vulns", []) or []:
            fix = ", ".join(vuln.get("fix_versions") or []) or "no fix listed"
            line = f"{name} {version}: {vuln.get('id', '?')} (fix: {fix})"
            findings.append(line)
            print(f"::error title=pip-audit::{_escape(line)}")

    skipped = report.get("audit_skips") or report.get("skips") or []
    for item in skipped:
        if isinstance(item, dict):
            print(f"skip: {item.get('name')} — {item.get('reason') or item.get('skip_reason')}")
        else:
            print(f"skip: {item}")

    if findings:
        print(f"FAIL: {len(findings)} known vulnerability finding(s):")
        for line in findings:
            print(f"  - {line}")
        return 1
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "unknown error").strip()[:1000]
        print(f"::error title=pip-audit exit {completed.returncode}::{_escape(detail)}")
        print(f"FAIL: pip-audit exited {completed.returncode}: {detail}")
        return 1
    print("OK: pip-audit found no known vulnerabilities.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
