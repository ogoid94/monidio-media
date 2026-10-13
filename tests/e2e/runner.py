#!/usr/bin/env python3
"""E2E Test Runner CLI for Media Tracker Milestone M0.

Provides an orchestrated interface to run requirement-driven test suites:
- All tiers (default)
- By tier: --tier 1, --tier 2, --tier 3, --tier 4
- Dedicated failure tests: --failure-tests
- Formatted summary report

Usage:
  python tests/e2e/runner.py [--tier {1,2,3,4}] [--failure-tests] [--verbose]
"""

from __future__ import annotations

import argparse
import sys
import time
from typing import Sequence

import pytest


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Media Tracker E2E Test Suite Runner")
    parser.add_argument(
        "--tier",
        type=int,
        choices=[1, 2, 3, 4],
        help="Run tests for a specific tier (1: Features, 2: Boundaries, 3: Combos, 4: Scenarios)",
    )
    parser.add_argument(
        "--failure-tests",
        action="store_true",
        help="Run only dedicated failure mode tests (FT-1..FT-8)",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable verbose pytest output",
    )
    parser.add_argument(
        "--marker",
        type=str,
        help="Custom pytest marker expression (e.g. 'tier1 or failure')",
    )
    return parser.parse_args(argv)


def run_tests(args: argparse.Namespace) -> int:
    pytest_args = ["-c", "pytest.ini"]

    if args.verbose:
        pytest_args.append("-v")

    if args.tier:
        pytest_args.extend(["-m", f"tier{args.tier}"])
    elif args.failure_tests:
        pytest_args.extend(["-m", "failure"])
    elif args.marker:
        pytest_args.extend(["-m", args.marker])
    else:
        # Default: run all e2e test files
        pytest_args.append("tests/e2e")

    print("=" * 70)
    print("Media Tracker E2E Test Runner (Milestone M0 Scaffold)")
    print(f"Targeting: {pytest_args}")
    print("=" * 70)

    start_time = time.time()
    exit_code = pytest.main(pytest_args)
    duration = time.time() - start_time

    print("-" * 70)
    print(f"Test Run Completed in {duration:.2f}s with status code {exit_code}")
    print("=" * 70)

    return int(exit_code)


def main() -> None:
    args = parse_args()
    code = run_tests(args)
    sys.exit(code)


if __name__ == "__main__":
    main()
