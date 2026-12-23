"""Common fail-fast order for all mutations. No knowledge of the changed file or edit."""
import sys
import unittest
from pathlib import Path
import stage_f.coupling
import stage_f.experiments
from tests import test_stage_f_acceptance as acceptance


def all_cases(suite):
    for case in suite:
        if isinstance(case,unittest.TestSuite):
            yield from all_cases(case)
        else:
            yield case


def main():
    costs = {line.split()[1]: float(line.split()[0])
             for line in Path("tests/clean_timings.txt").read_text().splitlines()}
    cases = []
    for name in ("authority","independence","governance","interactions","adversarial"):
        suite = unittest.defaultTestLoader.loadTestsFromName("tests.test_stage_f_"+name)
        for test in all_cases(suite):
            if isinstance(test, unittest.loader._FailedTest):
                raise RuntimeError("failed test import")
            cases.append((name,test))
    if len(cases) < len(costs) or set(costs) - {t.id() for _,t in cases}:
        raise RuntimeError("incomplete suite")
    cases.sort(key=lambda pair: costs.get(pair[1].id(), float("inf")))
    # The same short acceptance cases precede expensive simulations on every run.
    checked = False
    for name,test in cases:
        if not checked and costs.get(test.id(), 1) > 0.15:
            checked = True
            for case in acceptance.CASES:
                if case.case_id == "SF10b":
                    continue  # 186 schedules run in the full gate below
                try:
                    case.run(acceptance.faults_for())
                except Exception as exc:
                    stop="" if isinstance(exc,AssertionError) else " (stopped with an error)"
                    if stop:
                        print("STOP_DETAIL",type(exc).__name__, str(exc)[:180])
                    print(f"DETECTED noticed by acceptance: {case.case_id} {type(exc).__name__}{stop}")
                    return 1
        result=unittest.TestResult()
        test.run(result)
        if not result.wasSuccessful():
            if not (result.failures or result.errors):
                raise RuntimeError("unclassified result")
            stop=" (stopped with an error)" if result.errors else ""
            if result.errors:
                print("STOP_DETAIL", result.errors[0][1].rstrip().splitlines()[-1][:220])
            print(f"DETECTED noticed by {name}: {test._testMethodName}{stop}")
            return 1
    try:
        return acceptance.main()
    except Exception as exc:
        stop="" if isinstance(exc,(AssertionError,acceptance.GateFailure)) else " (stopped with an error)"
        print(f"DETECTED noticed by acceptance: {str(exc).splitlines()[0][:80]}{stop}")
        return 1


if __name__=="__main__":
    sys.exit(main())
