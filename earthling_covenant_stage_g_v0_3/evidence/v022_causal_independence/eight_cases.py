"""Who may close which review in each of the eight order combinations, and what the ledger records.

    PYTHONPATH=. python3 -B evidence/v022_causal_independence/eight_cases.py

Child = hold-a (exception at A, loss L). Intermediate = mid-moves (ordinary, at mid). Root = root-holds-c
(exception at the root, loss M). "outside" is a panel with no part in any order, approval or loss.
"""
from itertools import product

from tests.stage_f_v021_fixtures import OUTSIDE, PANELS, scene

NAMES = ("hold-a", "mid-moves", "root-holds-c")

for present in product((False, True), repeat=3):
    orders = tuple(n for n, on in zip(NAMES, present) if on)
    s = scene(*orders)
    t = s.tree
    print(f"\norders in force: {', '.join(orders) or 'none'}")
    print(f"  awards A, B, C: {', '.join(map(str, s.awards()))}   applied: {', '.join(s.applied()) or 'none'}   "
          f"L: {t.loss_usage('L') if 'L' in t.losses else 0}   M: {t.loss_usage('M') if 'M' in t.losses else 0}")
    for case in s.cases():
        rec = s.record(case.node_id, case.kind)
        panels = {**{n: PANELS[n] for n in NAMES}, "outside": OUTSIDE}
        verdict = {n: "barred" if s.barred(case.node_id, case.kind, p) else "may review" for n, p in panels.items()}
        print(f"  {case.case_id}")
        print(f"    accounting jurisdiction: {rec['accounting_jurisdiction']}")
        print(f"    contributing orders:     {rec['contributing_orders']}")
        print("    overlap only:",rec["overlap_excluded_orders"],"precautionary:",rec["precautionary_orders"])
        print(f"    panels:                  {verdict}")
        for found in rec["determination"]:
            for w in found["witnesses"]:
                print(f"    {w['order']} contributes: with {w['others_present'] or 'no other order'} in force, "
                      f"[cut, withheld, transferred] goes from {[str(v) for v in w['without']]} "
                      f"to {[str(v) for v in w['with']]}")
