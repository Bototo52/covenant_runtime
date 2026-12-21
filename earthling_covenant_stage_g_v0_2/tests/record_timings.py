"""Write tests/clean_timings.txt: one unchanged run of the five suites, each test timed alone.

The mutation runner sorts by these timings so every planted bug faces the same fail-fast order.
Usage, from the package root: PYTHONPATH=. python3 -B tests/record_timings.py
"""
from pathlib import Path
import time
import unittest

from tests.mutation_run import all_cases


def main():
    lines = []
    for name in ("authority", "independence", "governance", "interactions", "adversarial"):
        for test in all_cases(unittest.defaultTestLoader.loadTestsFromName("tests.test_stage_f_" + name)):
            result, start = unittest.TestResult(), time.perf_counter()
            test.run(result)
            if not result.wasSuccessful():
                raise SystemExit(f"{test.id()} fails on the unchanged tree")
            lines.append(f"{time.perf_counter() - start:.6g} {test.id()}")
    Path("tests/clean_timings.txt").write_text("\n".join(lines) + "\n")
    print(len(lines), "tests timed")


if __name__ == "__main__":
    main()
