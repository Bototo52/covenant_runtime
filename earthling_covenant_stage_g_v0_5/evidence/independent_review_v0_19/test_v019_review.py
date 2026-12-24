"""Independent checks for Stage F v0.19. Run from the release root with this folder on PYTHONPATH.

    PYTHONPATH=.:$R python3 -B $R/test_v019_review.py

ParentShare      Amendment 5 §2. Fails on v0.19: 30 of 72 grid settings, and the exception-above case.
OperatingSource  Amendment 4 §2.4 for operating claims. Passes on v0.19; fails with the eligibility check removed.
ContributorBar   Amendment 5 §1 beyond the bundled tests. Passes on v0.19; fails on v0.18.

No fault switch is set. The checks use unmodified production code, the release's fixtures and its own tests' setups.
"""
from fractions import Fraction as F
import unittest
from unittest.mock import patch

import stage_f.coupling as C
from stage_f.coupling import InvariantError
import tests.stage_f_v019_checks as v019

import probe_bystander
import probe_option_a
import probe_option_a_above


class ParentShare(unittest.TestCase):
    """No unit of a claimant's cut may be charged twice or left uncharged (Amendment 5, principle and §2)."""

    def test_every_grid_setting_accounts_for_the_cut_once(self):
        bad = probe_option_a.main()
        self.assertEqual([(str(r["hold"]), str(r["h"]), str(r["r"])) for r in bad], [], f"{len(bad)} of 72 settings")

    def test_an_exception_above_the_parent_changes_nothing_for_a(self):
        without = probe_option_a_above.run(True, True, False)
        with_above = probe_option_a_above.run(True, True, True)
        self.assertEqual((without["kept_back_A"], without["loss_L"]), ("0", "0"))
        self.assertEqual((with_above["kept_back_A"], with_above["loss_L"]), ("0", "0"))
        self.assertEqual(with_above["extraction"]["mid"], "4/3")


class OperatingSource(unittest.TestCase):
    """Only the operating fill is altered, so a refusal can come only from the eligibility check."""

    def test_operating_paid_from_exception_supply_is_refused(self):
        real = C.proportional_fill

        def operating_only(asks, groups, *rest, **kw):
            out = real(asks, groups, *rest, **kw)
            return {**out, ("B", "b"): F(1)} if asks.get(("B", "b")) == 1 else out

        for tier in ("root", "mid"):
            with self.subTest(tier=tier):
                t, x = v019.SourceEligibilityOperating()._fixture(tier)
                before, state = t.checkpoint(), t.state
                with patch("stage_f.coupling.proportional_fill", side_effect=operating_only):
                    with self.assertRaises(InvariantError) as caught:
                        t.run_round(1, x)
                self.assertIn("non-preservation service", str(caught.exception))
                self.assertEqual((t.checkpoint(), t.state), (before, state))


class ContributorBar(unittest.TestCase):
    def test_a_panel_whose_order_cut_c_may_not_review_c(self):
        out = probe_bystander.run(True)
        self.assertEqual(out["round2"]["C"], F(3, 62))           # the root's order, naming only A and B, cuts c
        self.assertTrue(out["root_panel_reviews_C"].startswith("refused"), out["root_panel_reviews_C"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
