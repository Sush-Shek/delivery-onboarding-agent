"""Clean-code gate: complexity, maintainability, dead code, docstrings, forbidden calls.

Exit code 1 on any finding. Run: ``uv run python scripts/clean_code_check.py``.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

from radon.complexity import cc_visit
from radon.metrics import mi_visit

SRC = Path("src")
MAX_COMPLEXITY = 10
MIN_MAINTAINABILITY = 20.0  # radon rank A
FORBIDDEN = (
    re.compile(r"^\s*print\("),
    re.compile(r"\bbreakpoint\(\)"),
    re.compile(r"\bimport pdb\b"),
)
TODO_WITHOUT_TICKET = re.compile(r"\b(TODO|FIXME)\b(?!.*[A-Z]+-\d+)")


def _run(cmd: list[str]) -> tuple[int, str]:
    result = subprocess.run(cmd, capture_output=True, text=True, check=False)  # noqa: S603
    return result.returncode, result.stdout + result.stderr


def check_complexity() -> list[str]:
    """Flag functions above rank B and modules below the maintainability floor."""
    findings: list[str] = []
    for file in SRC.rglob("*.py"):
        code = file.read_text(encoding="utf-8")
        findings += [
            f"{file}:{b.lineno} {b.name} complexity {b.complexity} > {MAX_COMPLEXITY}"
            for b in cc_visit(code)
            if b.complexity > MAX_COMPLEXITY
        ]
        mi = mi_visit(code, multi=True)
        if mi < MIN_MAINTAINABILITY:
            findings.append(f"{file} maintainability index {mi:.1f} < {MIN_MAINTAINABILITY}")
    return findings


def check_forbidden() -> list[str]:
    """Flag print, debugger calls and TODOs without a ticket id."""
    findings: list[str] = []
    for file in SRC.rglob("*.py"):
        for no, line in enumerate(file.read_text(encoding="utf-8").splitlines(), 1):
            if file.name != "cli.py" and any(p.search(line) for p in FORBIDDEN):
                findings.append(f"{file}:{no} forbidden call")
            if TODO_WITHOUT_TICKET.search(line):
                findings.append(f"{file}:{no} TODO without ticket id")
    return findings


def check_tools() -> list[str]:
    """Run vulture and interrogate."""
    findings: list[str] = []
    code, out = _run([sys.executable, "-m", "vulture", str(SRC), "--min-confidence", "80"])
    if code:
        findings.append("vulture: " + out.strip())
    code, out = _run([sys.executable, "-m", "interrogate", "-q", "--fail-under", "90", str(SRC)])
    if code:
        findings.append("interrogate: " + out.strip())
    return findings


def main() -> int:
    """Run every check and print a report."""
    findings = check_complexity() + check_forbidden() + check_tools()
    for finding in findings:
        print(finding)
    print(f"clean-code: {len(findings)} finding(s)")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
