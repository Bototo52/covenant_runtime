"""Verify the v0.5.6 demo and run every test once, with no skips."""
from pathlib import Path
import subprocess
import sys
import unittest

from runtime import LEDGER_VERSION


def main():
    if LEDGER_VERSION != "0.5.6":
        raise SystemExit(f"Unexpected ledger version {LEDGER_VERSION}")
    here = Path(__file__).resolve().parent
    demo = subprocess.run(
        [sys.executable, "-B", "demo.py"], cwd=here, check=True,
        text=True, stdout=subprocess.PIPE,
    ).stdout
    print(demo, end="", flush=True)
    expected = [f"Review day {day} paid by: review_reserve" for day in range(1, 8)]
    if [line for line in demo.splitlines() if line.startswith("Review day ")] != expected:
        raise SystemExit("Expected seven daily reserve charges")
    if "Commons after review: {'balance': 0, 'unsettled_arrears': 0}" not in demo.splitlines():
        raise SystemExit("Unexpected final commons balance or arrears")
    if "Next storage period paid by: arrears" not in demo.splitlines():
        raise SystemExit("Expected the unpaid period to become arrears")
    if "Child still preserved: refused" not in demo.splitlines():
        raise SystemExit("Expected the child to remain refused and preserved")
    if "Family owes: 9" not in demo.splitlines():
        raise SystemExit("Expected a debt of 9: 1 commons, 7 review, 1 unpaid")
    if "Saving over a stopped child denied: a stopped actor's saved state cannot be replaced" \
            not in demo.splitlines():
        raise SystemExit("Expected the stopped child to keep its saved state")
    if not any(line.startswith("New family under its parent company denied: ") for line in demo.splitlines()):
        raise SystemExit("Expected the block to reach the parent company")
    if demo.splitlines()[-1] != "New family admitted after repayment":
        raise SystemExit("Expected the ban to lift after repayment")
    suite = unittest.defaultTestLoader.discover(str(here))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if (not result.wasSuccessful() or result.testsRun != 141 or result.skipped
            or result.expectedFailures):
        raise SystemExit("v0.5.6 requires 141 passing tests and no skips or expected failures")


if __name__ == "__main__":
    main()
