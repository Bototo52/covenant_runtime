"""Amendment 4 §2.4 for operating claims: does the settlement check refuse operating service paid from exception supply?

The fixture is v0.19's own SourceEligibilityOperating: the constrained commons has no ordinary supply and a one-unit
exception; A needs 2 (all-or-nothing), B has an operating claim of 1. Only the operating fill is altered, to pay B 1.
v0.19's own test replaces every call to proportional_fill, which also changes preservation and trips an older check.

Usage: PYTHONPATH=<release> python3 -B probe_operating.py
"""
from fractions import Fraction as F
from unittest.mock import patch

import stage_f.coupling as C
from stage_f.coupling import InvariantError
from tests.stage_f_v019_checks import SourceEligibilityOperating

real = C.proportional_fill


def operating_only(asks, groups, *rest, **kw):
    out = real(asks, groups, *rest, **kw)
    if asks.get(("B", "b")) == 1:                              # the operating call: B asks 1
        out = {**out, ("B", "b"): F(1)}
    return out


for tier in ("root", "mid"):
    t, x = SourceEligibilityOperating()._fixture(tier)
    before = t.checkpoint()
    with patch("stage_f.coupling.proportional_fill", side_effect=operating_only):
        try:
            r = t.run_round(1, x)
            print(tier, "settled: B got", r.nodes["B"].delivered_total, "| harvest", r.nodes[tier].flow.step.extraction,
                  "| ledger problems", t.problems(t.checkpoint()))
        except InvariantError as e:
            print(tier, "refused:", e, "| checkpoint unchanged:", t.checkpoint() == before)
