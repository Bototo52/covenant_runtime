"""Independent switch-neutralization audit for Stage E v0.1 (SE01-SE11)."""
from __future__ import annotations

import csv
from pathlib import Path
import sys
import traceback
from unittest.mock import patch

import tests.test_stage_e_acceptance as acc
from stage_e.capacity_controller import ControllerFaultConfig
from stage_e.counterfactual import CounterfactualFaultConfig
from stage_e.ecology import EcologyFaultConfig
from stage_e.stage_bcde_bridge import BridgeFaultConfig

SWITCH_MAP = {
    "SE01": ("stage_e.capacity_controller.ControllerFaultConfig", "borrow_next_growth"),
    "SE02": ("stage_e.ecology.EcologyFaultConfig", "use_float_growth"),
    "SE03": ("stage_e.stage_bcde_bridge.BridgeFaultConfig", "deduct_full_budget_instead_of_spent"),
    "SE04": ("stage_e.ecology.EcologyFaultConfig", "free_reserve_deposit"),
    "SE05": ("stage_e.stage_bcde_bridge.BridgeFaultConfig", "pay_discretionary_before_operating"),
    "SE06": ("stage_e.capacity_controller.ControllerFaultConfig", "rely_on_stage_b_indivisibility_only"),
    "SE07": ("stage_e.ecology.EcologyFaultConfig", "clamp_stock_to_floor"),
    "SE08": ("stage_e.stage_bcde_bridge.BridgeFaultConfig", "assume_withheld_is_saved"),
    "SE09": ("stage_e.stage_bcde_bridge.BridgeFaultConfig", "skip_round_chronology_and_checkpoint"),
    "SE10": ("stage_e.stage_bcde_bridge.BridgeFaultConfig", "commit_state_non_atomically"),
    "SE11": ("stage_e.counterfactual.CounterfactualFaultConfig", "ignore_governance_in_counterfactual"),
}


def _neutralized_factory(cls, field_name):
    def _ctor(*args, **kwargs):
        kwargs[field_name] = False
        return cls(*args, **kwargs)
    return _ctor


def main() -> int:
    rows = []
    distinct_switches = set()
    clean_ok = fault_caught = neutral_ok = 0

    cls_lookup = {
        "stage_e.capacity_controller.ControllerFaultConfig": ControllerFaultConfig,
        "stage_e.ecology.EcologyFaultConfig": EcologyFaultConfig,
        "stage_e.stage_bcde_bridge.BridgeFaultConfig": BridgeFaultConfig,
        "stage_e.counterfactual.CounterfactualFaultConfig": CounterfactualFaultConfig,
    }

    for case in acc.ALL_11_CASES:
        target_cls_path, field = SWITCH_MAP[case.case_id]
        distinct_switches.add((target_cls_path, field))

        # 1. Clean run
        case.run(False)
        clean_ok += 1

        # 2. Planted fault run
        assert_line = None
        try:
            case.run(True)
        except AssertionError:
            tb = traceback.extract_tb(sys.exc_info()[2])
            for frame in reversed(tb):
                if frame.filename.endswith("test_stage_e_acceptance.py"):
                    assert_line = frame.lineno
                    break
            fault_caught += 1
        else:
            raise SystemExit(f"Fault not caught for {case.case_id}")

        # 3. Neutralized switch run (must pass even when fault=True is passed!)
        real_cls = cls_lookup[target_cls_path]
        attr_name = target_cls_path.rsplit(".", 1)[1]
        with patch.object(acc, attr_name, side_effect=_neutralized_factory(real_cls, field)):
            case.run(True)
            neutral_ok += 1

        rows.append([case.case_id, f"{attr_name}.{field}", assert_line, "PASS", "CAUGHT", "PASS"])

    out_csv = Path("evidence/stage_e_switches.csv")
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    with out_csv.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["case_id", "switch", "assertion_line", "clean", "fault", "neutralized"])
        w.writerows(rows)

    print(
        f"{clean_ok} clean cases, {fault_caught} assertion catches, "
        f"{neutral_ok} neutralized passes, {len(distinct_switches)} distinct switches"
    )
    return 0 if (clean_ok == fault_caught == neutral_ok == len(distinct_switches) == 11) else 1


if __name__ == "__main__":
    sys.exit(main())
