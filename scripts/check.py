"""Run the full quality gate: format, lint, type-check, test.

One entry point so that a developer, a git hook and CI all run exactly the same commands
in the same order. Every stage runs even when an earlier one fails, so a single invocation
reports every problem instead of only the first.

Usage::

    python scripts/check.py            # format check, lint, mypy, unit tests + coverage
    python scripts/check.py --fix      # reformat in place instead of only checking
    python scripts/check.py --no-cov   # skip the coverage gate (faster inner loop)
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

#: Minimum line coverage, matching the target in CLAUDE.md.
COVERAGE_FLOOR = 85


@dataclass(frozen=True)
class Stage:
    """One command in the quality gate.

    Attributes:
        name: Short label printed in the summary.
        command: Argument vector to run.
    """

    name: str
    command: list[str]


def build_stages(fix: bool, coverage: bool) -> list[Stage]:
    """Assemble the stages to run.

    Args:
        fix: Reformat in place rather than only checking formatting.
        coverage: Whether to enforce the coverage floor.

    Returns:
        The ordered list of stages.
    """
    black = ["black", "."] if fix else ["black", "--check", "--diff", "."]
    pytest_command = ["python", "-m", "pytest", "-m", "not e2e", "-q"]
    if coverage:
        pytest_command += [
            "--cov",
            f"--cov-fail-under={COVERAGE_FLOOR}",
            "--cov-report=term-missing",
        ]

    return [
        Stage("black", black),
        Stage("flake8", ["flake8"]),
        Stage("mypy", ["mypy", "src"]),
        Stage("pytest", pytest_command),
    ]


def run(stage: Stage) -> int:
    """Run one stage and echo its output.

    Args:
        stage: The stage to run.

    Returns:
        The process exit code.
    """
    print(f"\n=== {stage.name}: {' '.join(stage.command)} ===", flush=True)
    completed = subprocess.run(stage.command, cwd=REPO_ROOT, check=False)
    return completed.returncode


def main(argv: list[str] | None = None) -> int:
    """Run every stage and report which failed.

    Args:
        argv: Command-line arguments, defaulting to ``sys.argv[1:]``.

    Returns:
        ``0`` when every stage passed, ``1`` otherwise.
    """
    parser = argparse.ArgumentParser(description="Run the AutoPilot quality gate.")
    parser.add_argument("--fix", action="store_true", help="reformat in place")
    parser.add_argument("--no-cov", action="store_true", help="skip the coverage gate")
    args = parser.parse_args(argv)

    failures = [stage.name for stage in build_stages(args.fix, not args.no_cov) if run(stage) != 0]

    print("\n" + "=" * 60)
    if failures:
        print(f"FAILED: {', '.join(failures)}")
        return 1
    print("All checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
