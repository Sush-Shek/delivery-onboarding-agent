#!/usr/bin/env python3
"""Clean-code gate for the delivery onboarding agent.

Runs a fixed set of static checks over the application source tree and exits
non-zero when any of them fails. The checks are deliberately not configurable
beyond the thresholds below, because the CI gate must behave identically on a
laptop, in pre-commit and in the pipeline.

Checks:
    syntax: every module under the path parses.
    complexity: radon cyclomatic complexity per function <= 10 (rank B).
    maintainability: radon maintainability index per module >= 20 (radon rank A).
    dead-code: vulture finds nothing at or above 80 percent confidence.
    docstring-coverage: interrogate docstring coverage >= 90 percent.
    forbidden-constructs: no ``print()`` outside ``cli.py``, no ``breakpoint()``,
        no ``pdb``/``ipdb``/``pudb`` imports.
    todo-tickets: every ``TODO``/``FIXME`` line carries a ticket id such as
        ``ONB-123``.
    module-docstrings: every module of the application package has a docstring.

Usage:
    uv run python scripts/clean_code_check.py [--path src] [--json]

Exit codes:
    0: all checks passed.
    1: at least one check failed.
    2: invalid invocation (for example the path does not exist).
"""

import argparse
import ast
import importlib
import json
import re
import subprocess
import sys
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final, NamedTuple

REPO_ROOT: Final[Path] = Path(__file__).resolve().parent.parent
DEFAULT_PATH: Final[Path] = REPO_ROOT / "src"
PACKAGE_NAME: Final[str] = "onboarding_agent"

DEFAULT_MAX_COMPLEXITY: Final[int] = 10
DEFAULT_MIN_MAINTAINABILITY: Final[float] = 20.0  # radon rank A (0-100 scale)
DEFAULT_VULTURE_CONFIDENCE: Final[int] = 80
DEFAULT_MIN_DOCSTRING_COVERAGE: Final[float] = 90.0

# Files in which print() is a legitimate user-facing output channel.
PRINT_ALLOWED_FILES: Final[frozenset[str]] = frozenset({"cli.py"})
DEBUGGER_MODULES: Final[frozenset[str]] = frozenset({"pdb", "ipdb", "pudb"})
MARKER_PATTERN: Final[re.Pattern[str]] = re.compile(r"\b(?:TODO|FIXME)\b")
TICKET_PATTERN: Final[re.Pattern[str]] = re.compile(r"\b[A-Z][A-Z0-9]*-\d+\b")
VULTURE_LINE_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"^(?P<file>.+?):(?P<line>\d+): (?P<message>.+)$"
)

INTERROGATE_BASE_PATTERN: Final[re.Pattern[str]] = re.compile(r"Coverage for (?P<base>.+?)\s*=")
VULTURE_DEAD_CODE_EXIT: Final[int] = 3
TOOL_TIMEOUT_SECONDS: Final[int] = 300
TIMEOUT_EXIT: Final[int] = 124
NOT_RUNNABLE_EXIT: Final[int] = 127
EXIT_OK: Final[int] = 0
EXIT_FAILED: Final[int] = 1
EXIT_USAGE: Final[int] = 2
SKIPPED_DIRECTORIES: Final[frozenset[str]] = frozenset(
    {"__pycache__", ".venv", ".git", "node_modules"}
)


@dataclass(frozen=True, slots=True)
class Thresholds:
    """Numeric limits applied by the checks.

    Attributes:
        max_complexity: Highest cyclomatic complexity allowed per function.
        min_maintainability: Lowest maintainability index allowed per module.
        vulture_confidence: Minimum vulture confidence that counts as a finding.
        min_docstring_coverage: Lowest docstring coverage percentage allowed.
    """

    max_complexity: int = DEFAULT_MAX_COMPLEXITY
    min_maintainability: float = DEFAULT_MIN_MAINTAINABILITY
    vulture_confidence: int = DEFAULT_VULTURE_CONFIDENCE
    min_docstring_coverage: float = DEFAULT_MIN_DOCSTRING_COVERAGE


@dataclass(frozen=True, slots=True)
class Finding:
    """A single problem reported by a check.

    Attributes:
        file: Repository-relative path, or an empty string for tool-level problems.
        line: One-based line number, or 0 when not applicable.
        message: Human-readable description of the problem.
    """

    file: str
    line: int
    message: str

    def location(self) -> str:
        """Return ``file:line`` for display, or a placeholder for tool-level findings.

        Returns:
            The location string.
        """
        if not self.file:
            return "(tool)"
        return f"{self.file}:{self.line}" if self.line else self.file


@dataclass(slots=True)
class CheckResult:
    """Outcome of one check.

    Attributes:
        name: Short identifier of the check.
        summary: One-line description of what was examined.
        findings: Problems found; the check passes when this list is empty.
    """

    name: str
    summary: str = ""
    findings: list[Finding] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        """Whether the check found no problems.

        Returns:
            True when there are no findings.
        """
        return not self.findings


@dataclass(frozen=True, slots=True)
class SourceModule:
    """A Python source file loaded for analysis.

    Attributes:
        path: Absolute path of the file.
        text: File contents, empty when the file could not be read.
        tree: Parsed AST, or None when reading or parsing failed.
        error: Description of the read or parse failure, if any.
        error_line: Line of the parse failure, 0 when unknown.
    """

    path: Path
    text: str
    tree: ast.Module | None
    error: str | None = None
    error_line: int = 0


class RadonApi(NamedTuple):
    """The subset of the radon API used by the complexity checks."""

    cc_visit: Callable[..., Any]
    cc_rank: Callable[..., Any]
    mi_visit: Callable[..., Any]


def display_path(path: Path) -> str:
    """Format a path relative to the repository root when possible.

    Args:
        path: Any filesystem path.

    Returns:
        A POSIX-style path, relative to the repository root if the path is inside it.
    """
    try:
        relative = path.resolve().relative_to(REPO_ROOT)
    except ValueError:
        return path.as_posix()
    return relative.as_posix()


def find_python_files(root: Path) -> list[Path]:
    """List the Python files below a directory in a stable order.

    Args:
        root: Directory to search.

    Returns:
        Sorted list of ``.py`` files, skipping caches and virtual environments.
    """
    return sorted(
        path
        for path in root.rglob("*.py")
        if not SKIPPED_DIRECTORIES.intersection(path.relative_to(root).parts)
    )


def load_module(path: Path) -> SourceModule:
    """Read and parse one source file.

    Args:
        path: File to load.

    Returns:
        The loaded module; ``tree`` is None and ``error`` is set on failure.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return SourceModule(path, "", None, f"cannot read file: {exc}")
    try:
        tree = ast.parse(text, filename=str(path))
    except SyntaxError as exc:
        return SourceModule(path, text, None, f"syntax error: {exc.msg}", exc.lineno or 0)
    return SourceModule(path, text, tree)


def parsed(modules: Iterable[SourceModule]) -> Iterator[tuple[SourceModule, ast.Module]]:
    """Yield only the modules that parsed successfully, with their AST.

    Args:
        modules: Loaded modules.

    Yields:
        Pairs of module and its parsed tree.
    """
    for module in modules:
        if module.tree is not None:
            yield module, module.tree


def run_module(module: str, args: Sequence[str]) -> tuple[int, str]:
    """Run ``python -m <module>`` in the repository root and capture its output.

    Args:
        module: Importable module that provides a command line interface.
        args: Arguments passed to the module.

    Returns:
        Tuple of exit code and combined stdout and stderr text.
    """
    command = [sys.executable, "-m", module, *args]
    try:
        completed = subprocess.run(  # noqa: S603 - fixed argv, no shell, no untrusted input
            command,
            capture_output=True,
            text=True,
            check=False,
            cwd=REPO_ROOT,
            timeout=TOOL_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        return TIMEOUT_EXIT, f"{module} timed out after {TOOL_TIMEOUT_SECONDS}s"
    except OSError as exc:
        return NOT_RUNNABLE_EXIT, f"cannot start {module}: {exc}"
    return completed.returncode, f"{completed.stdout}{completed.stderr}"


def tool_failure(tool: str, code: int, output: str) -> Finding:
    """Build a finding for a tool that failed in an unexpected way.

    Args:
        tool: Tool name.
        code: Exit code returned by the tool.
        output: Combined stdout and stderr of the tool.

    Returns:
        A tool-level finding with an installation hint when the module is missing.
    """
    hint = (
        " (not installed? run 'uv sync --locked --all-extras --dev')"
        if ("No module named" in output)
        else ""
    )
    tail = " | ".join(output.strip().splitlines()[-3:])
    return Finding("", 0, f"{tool} exited with code {code}{hint}: {tail}")


def check_syntax(modules: Sequence[SourceModule]) -> CheckResult:
    """Report files that cannot be read or parsed.

    Args:
        modules: Loaded modules.

    Returns:
        The check result.
    """
    result = CheckResult("syntax", f"{len(modules)} modules loaded")
    result.findings = [
        Finding(display_path(module.path), module.error_line, module.error)
        for module in modules
        if module.error is not None
    ]
    return result


def flatten_blocks(blocks: Iterable[Any]) -> Iterator[Any]:
    """Flatten radon blocks into individual functions and methods.

    Args:
        blocks: Top-level blocks returned by ``radon.complexity.cc_visit``.

    Yields:
        Every function, method and closure, without class containers.
    """
    for block in blocks:
        if hasattr(block, "methods"):
            yield from flatten_blocks(block.methods)
            yield from flatten_blocks(getattr(block, "inner_classes", []))
        else:
            yield block
            yield from flatten_blocks(getattr(block, "closures", []))


def import_radon() -> RadonApi:
    """Import radon lazily so that a missing install becomes a finding.

    Returns:
        The radon functions used by the checks.

    Raises:
        ImportError: If radon is not installed.
    """
    complexity = importlib.import_module("radon.complexity")
    metrics = importlib.import_module("radon.metrics")
    return RadonApi(complexity.cc_visit, complexity.cc_rank, metrics.mi_visit)


def check_radon(
    modules: Sequence[SourceModule], thresholds: Thresholds
) -> tuple[CheckResult, CheckResult]:
    """Run the cyclomatic complexity and maintainability index checks.

    Args:
        modules: Loaded modules.
        thresholds: Limits to apply.

    Returns:
        Tuple of the complexity result and the maintainability result.
    """
    complexity = CheckResult("complexity")
    maintainability = CheckResult("maintainability")
    try:
        radon = import_radon()
    except ImportError as exc:
        missing = Finding(
            "", 0, f"radon is not installed ({exc}); run 'uv sync --locked --all-extras --dev'"
        )
        complexity.findings.append(missing)
        maintainability.findings.append(missing)
        return complexity, maintainability

    function_count = 0
    for module, _tree in parsed(modules):
        rel = display_path(module.path)
        for block in flatten_blocks(radon.cc_visit(module.text)):
            function_count += 1
            if block.complexity > thresholds.max_complexity:
                name = getattr(block, "fullname", block.name)
                rank = radon.cc_rank(block.complexity)
                complexity.findings.append(
                    Finding(
                        rel,
                        block.lineno,
                        f"{name} has cyclomatic complexity {block.complexity} (rank {rank}); "
                        f"maximum is {thresholds.max_complexity}",
                    )
                )
        index = float(radon.mi_visit(module.text, multi=True))
        if index < thresholds.min_maintainability:
            maintainability.findings.append(
                Finding(
                    rel,
                    0,
                    f"maintainability index {index:.1f} is below "
                    f"{thresholds.min_maintainability:g}",
                )
            )
    complexity.summary = (
        f"{function_count} functions analysed, maximum allowed {thresholds.max_complexity}"
    )
    maintainability.summary = (
        f"{len(modules)} modules analysed, minimum allowed {thresholds.min_maintainability:g}"
    )
    return complexity, maintainability


def parse_vulture_output(output: str) -> list[Finding]:
    """Convert vulture output lines into findings.

    Args:
        output: Combined stdout and stderr of vulture.

    Returns:
        One finding per recognised output line.
    """
    matches = (VULTURE_LINE_PATTERN.match(line.strip()) for line in output.splitlines())
    return [
        Finding(display_path(Path(match["file"])), int(match["line"]), match["message"])
        for match in matches
        if match is not None
    ]


def check_dead_code(root: Path, thresholds: Thresholds) -> CheckResult:
    """Run vulture and report unused code at or above the confidence threshold.

    Args:
        root: Directory to analyse.
        thresholds: Limits to apply.

    Returns:
        The check result.
    """
    result = CheckResult("dead-code", f"vulture at {thresholds.vulture_confidence}% confidence")
    code, output = run_module(
        "vulture", [str(root), "--min-confidence", str(thresholds.vulture_confidence)]
    )
    if code == EXIT_OK:
        return result
    findings = parse_vulture_output(output) if code == VULTURE_DEAD_CODE_EXIT else []
    result.findings = findings or [tool_failure("vulture", code, output)]
    return result


def parse_interrogate_output(output: str) -> list[Finding]:
    """Extract per-file docstring misses from interrogate's verbose table.

    Args:
        output: Combined stdout and stderr of interrogate.

    Returns:
        One finding per file that has missing docstrings.
    """
    header = INTERROGATE_BASE_PATTERN.search(output)
    base = Path(header["base"]) if header else Path()
    findings: list[Finding] = []
    for raw in output.splitlines():
        cells = [cell.strip() for cell in raw.strip().strip("|").split("|")]
        if raw.lstrip().startswith("|") and len(cells) == 5 and cells[2].isdigit():  # noqa: PLR2004
            missed = int(cells[2])
            if missed > 0 and cells[0] != "TOTAL":
                findings.append(
                    Finding(
                        display_path(base / cells[0]),
                        0,
                        f"{missed} of {cells[1]} objects lack a docstring",
                    )
                )
    return findings


def check_docstring_coverage(root: Path, thresholds: Thresholds) -> CheckResult:
    """Run interrogate and enforce the minimum docstring coverage.

    Args:
        root: Directory to analyse.
        thresholds: Limits to apply.

    Returns:
        The check result.
    """
    result = CheckResult(
        "docstring-coverage", f"interrogate, minimum {thresholds.min_docstring_coverage:g}%"
    )
    code, output = run_module(
        "interrogate",
        [
            "-v",
            "--fail-under",
            f"{thresholds.min_docstring_coverage:g}",
            "--ignore-init-method",
            "--ignore-magic",
            str(root),
        ],
    )
    if code == EXIT_OK:
        return result
    verdict = next((ln.strip("- ") for ln in output.splitlines() if "RESULT:" in ln), "")
    findings = parse_interrogate_output(output)
    if verdict:
        result.summary = verdict
    result.findings = findings or [tool_failure("interrogate", code, output)]
    return result


def call_violation(node: ast.Call, filename: str) -> str | None:
    """Classify a call node as a forbidden construct.

    Args:
        node: Call expression.
        filename: Name of the file that contains the call.

    Returns:
        A message when the call is forbidden, otherwise None.
    """
    if not isinstance(node.func, ast.Name):
        return None
    if node.func.id == "print" and filename not in PRINT_ALLOWED_FILES:
        return "print() is only allowed in cli.py; use the structlog logger"
    if node.func.id == "breakpoint":
        return "breakpoint() must not be committed"
    return None


def import_violation(node: ast.AST) -> str | None:
    """Classify an import node as a forbidden debugger import.

    Args:
        node: Any AST node.

    Returns:
        A message when the node imports a debugger, otherwise None.
    """
    names: list[str] = []
    if isinstance(node, ast.Import):
        names = [alias.name for alias in node.names]
    elif isinstance(node, ast.ImportFrom) and node.module:
        names = [node.module]
    debuggers = sorted({name.split(".")[0] for name in names} & DEBUGGER_MODULES)
    if debuggers:
        return f"debugger import '{debuggers[0]}' must not be committed"
    return None


def check_forbidden_constructs(modules: Sequence[SourceModule]) -> CheckResult:
    """Find print calls, breakpoints and debugger imports.

    Args:
        modules: Loaded modules.

    Returns:
        The check result.
    """
    result = CheckResult("forbidden-constructs", "no print() outside cli.py, breakpoint(), pdb")
    for module, tree in parsed(modules):
        rel = display_path(module.path)
        for node in ast.walk(tree):
            message = (
                call_violation(node, module.path.name)
                if isinstance(node, ast.Call)
                else import_violation(node)
            )
            if message is not None:
                result.findings.append(Finding(rel, getattr(node, "lineno", 0), message))
    result.findings.sort(key=lambda finding: (finding.file, finding.line))
    return result


def check_todo_tickets(modules: Sequence[SourceModule]) -> CheckResult:
    """Find TODO and FIXME markers that do not reference a ticket.

    Args:
        modules: Loaded modules.

    Returns:
        The check result.
    """
    result = CheckResult("todo-tickets", "every TODO/FIXME names a ticket id such as ABC-123")
    for module in modules:
        rel = display_path(module.path)
        for number, line in enumerate(module.text.splitlines(), start=1):
            if MARKER_PATTERN.search(line) and not TICKET_PATTERN.search(line):
                result.findings.append(
                    Finding(rel, number, f"TODO/FIXME without a ticket id: {line.strip()}")
                )
    return result


def check_module_docstrings(root: Path, modules: Sequence[SourceModule]) -> CheckResult:
    """Require a module docstring in every module of the application package.

    Args:
        root: Directory that was analysed.
        modules: Loaded modules.

    Returns:
        The check result.
    """
    package_dir = root / PACKAGE_NAME
    package_root = package_dir if package_dir.is_dir() else root
    result = CheckResult("module-docstrings", f"every module under {display_path(package_root)}")
    for module, tree in parsed(modules):
        if module.path.is_relative_to(package_root) and ast.get_docstring(tree) is None:
            result.findings.append(
                Finding(display_path(module.path), 1, "missing module docstring")
            )
    return result


@dataclass(slots=True)
class Report:
    """Aggregate outcome of all checks.

    Attributes:
        path: Directory that was analysed.
        checks: Results in execution order.
    """

    path: str
    checks: list[CheckResult]

    @property
    def passed(self) -> bool:
        """Whether every check passed.

        Returns:
            True when no check has findings.
        """
        return all(check.passed for check in self.checks)

    def to_dict(self) -> dict[str, Any]:
        """Serialise the report for ``--json`` output.

        Returns:
            A JSON-compatible dictionary.
        """
        return {
            "path": self.path,
            "passed": self.passed,
            "checks": [
                {
                    "name": check.name,
                    "passed": check.passed,
                    "summary": check.summary,
                    "findings": [
                        {"file": item.file, "line": item.line, "message": item.message}
                        for item in check.findings
                    ],
                }
                for check in self.checks
            ],
        }


def render_text(report: Report) -> str:
    """Render the report as readable text.

    Args:
        report: The aggregate report.

    Returns:
        Multi-line text ending with an overall verdict.
    """
    lines = [f"Clean-code check of {report.path}", ""]
    for check in report.checks:
        status = "PASS" if check.passed else "FAIL"
        lines.append(f"[{status}] {check.name}: {check.summary}")
        lines.extend(f"       {item.location()}: {item.message}" for item in check.findings)
    failed = [check.name for check in report.checks if not check.passed]
    lines.append("")
    if failed:
        lines.append(
            f"RESULT: FAILED ({len(failed)} of {len(report.checks)} checks): {', '.join(failed)}"
        )
    else:
        lines.append(f"RESULT: PASSED ({len(report.checks)} checks)")
    return "\n".join(lines)


def run_checks(root: Path, thresholds: Thresholds) -> Report:
    """Run every check against a directory.

    Args:
        root: Directory to analyse.
        thresholds: Limits to apply.

    Returns:
        The aggregate report.
    """
    modules = [load_module(path) for path in find_python_files(root)]
    complexity, maintainability = check_radon(modules, thresholds)
    checks = [
        check_syntax(modules),
        complexity,
        maintainability,
        check_dead_code(root, thresholds),
        check_docstring_coverage(root, thresholds),
        check_forbidden_constructs(modules),
        check_todo_tickets(modules),
        check_module_docstrings(root, modules),
    ]
    return Report(display_path(root), checks)


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    """Parse command line arguments.

    Args:
        argv: Argument list, or None to read ``sys.argv``.

    Returns:
        The parsed namespace.
    """
    parser = argparse.ArgumentParser(
        prog="clean_code_check.py",
        description="Clean-code gate: complexity, maintainability, dead code, docstrings, hygiene.",
    )
    parser.add_argument(
        "--path",
        type=Path,
        default=DEFAULT_PATH,
        help="directory to analyse (default: <repo>/src)",
    )
    parser.add_argument(
        "--json",
        dest="as_json",
        action="store_true",
        help="print the report as JSON instead of text",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="also write the JSON report to this file (used by CI to keep an artifact)",
    )
    parser.add_argument("--max-complexity", type=int, default=DEFAULT_MAX_COMPLEXITY)
    parser.add_argument("--min-maintainability", type=float, default=DEFAULT_MIN_MAINTAINABILITY)
    parser.add_argument("--vulture-confidence", type=int, default=DEFAULT_VULTURE_CONFIDENCE)
    parser.add_argument(
        "--min-docstring-coverage", type=float, default=DEFAULT_MIN_DOCSTRING_COVERAGE
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point.

    Args:
        argv: Argument list, or None to read ``sys.argv``.

    Returns:
        Process exit code: 0 when every check passes, 1 when any fails, 2 on bad usage.
    """
    args = parse_args(argv)
    root: Path = args.path.resolve()
    if not root.is_dir():
        sys.stderr.write(f"error: --path {args.path} is not a directory\n")
        return EXIT_USAGE
    thresholds = Thresholds(
        max_complexity=args.max_complexity,
        min_maintainability=args.min_maintainability,
        vulture_confidence=args.vulture_confidence,
        min_docstring_coverage=args.min_docstring_coverage,
    )
    report = run_checks(root, thresholds)
    payload = json.dumps(report.to_dict(), indent=2)
    if args.output is not None:
        args.output.write_text(f"{payload}\n", encoding="utf-8")
    print(payload if args.as_json else render_text(report))
    return EXIT_OK if report.passed else EXIT_FAILED


if __name__ == "__main__":
    sys.exit(main())
