"""Run v0.19's SourceEligibilityOperating rounds and print which check refuses them.

Usage: PYTHONPATH=<release> python3 -B release_test_refusal.py
"""
from fractions import Fraction as F
from unittest.mock import patch
from stage_f.coupling import InvariantError
import tests.stage_f_v019_checks as v019
for tier in ("root", "mid"):
    t, x = v019.SourceEligibilityOperating()._fixture(tier)
    with patch("stage_f.coupling.proportional_fill", return_value={("A", "a"): F(0), ("B", "b"): F(1)}):
        try:
            t.run_round(1, x); print(tier, "settled")
        except InvariantError as e:
            print(tier, "refused:", e)
