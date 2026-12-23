"""Run each planted Stage G fault three ways: clean, switched on, and switched on but neutralized."""
from __future__ import annotations

import csv
from dataclasses import fields
from pathlib import Path
import sys
import traceback
from unittest.mock import patch

import tests.test_stage_g_acceptance as acc
from stage_g.faults import StageGFaults


def main() -> int:
    rows, used = [], set()
    real = acc.faults_for
    for case in acc.CASES:
        case.run(acc.faults_for())
        for switch, expected in case.catches.items():
            used.add(switch)
            line = caught = None
            try:
                case.run(acc.faults_for(switch))
            except acc.GateFailure as exc:
                caught = exc.check
                line = next(
                    f.lineno
                    for f in reversed(traceback.extract_tb(exc.__traceback__))
                    if f.filename.endswith("test_stage_g_acceptance.py") and f.name != "check"
                )
            if caught != expected:
                raise SystemExit(f"{case.case_id} {switch}: expected {expected}, caught {caught}")
            # Same call, same switch name, but the switch no longer reaches the host.
            with patch.object(acc, "faults_for", lambda name="", r=real: r()):
                case.run(acc.faults_for(switch))
            rows.append([case.case_id, switch, expected, line, "PASS", "CAUGHT", "PASS"])
    unused = {f.name for f in fields(StageGFaults)} - used
    if unused:
        raise SystemExit(f"switches without a test: {sorted(unused)}")
    out = Path("evidence/stage_g_switches.csv")
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["case_id", "switch", "check_that_failed", "line", "clean", "fault", "neutralized"])
        w.writerows(rows)
    print(
        f"{len(acc.CASES)} cases, {len(rows)} faults caught by the intended check, "
        f"{len(rows)} neutralized passes, 0 unused switches"
    )
    return 0


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("run with assertions enabled")
    sys.exit(main())
