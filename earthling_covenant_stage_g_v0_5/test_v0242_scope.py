"""Compatibility observations for the deferred per-order question, not a new ruling."""
import unittest
from contextlib import redirect_stdout
from fractions import Fraction as F
from io import StringIO
from pathlib import Path
from runpy import run_path

from test_v0241_ruling import settle


def scene(name, ceiling, prior=0):
    with redirect_stdout(StringIO()):
        data = run_path(str(Path(__file__).parent / "review_r2" / (name + ".py")))
    return settle(data["anc"], data["auto"], data["proposals"],
                  dict.fromkeys(data["proposals"], ceiling), used=F(prior))


class PerOrderCompatibility(unittest.TestCase):
    def test_individual_referral_precedes_group(self):
        solver, result = scene("per_order_check_case", F(3, 4))
        self.assertIn("h2", solver.replay({"h2"}).applied)
        self.assertFalse(result.applied)
        self.assertIn("its exception", result.aside["h2"])
        for node in ("h2/h3", "h2/h4"):
            self.assertIn("combined debits", result.aside[node])

    def test_room_for_all(self):
        _, result = scene("per_order_check_case", F(5, 4))
        self.assertEqual(set(result.applied), {"h2", "h2/h3", "h2/h4"})
        self.assertFalse(result.aside)

    def test_3687_root_and_two_holds(self):
        solver, result = scene("case_3687", F(3, 4), F(1, 4))
        self.assertIn("root", solver.admissible)
        self.assertIn("its exception", result.aside["root"])
        self.assertEqual(set(result.applied), {"h0", "h0/h1"})
        self.assertEqual(sum(u.counted for u in result.uses.values()), F(1, 4))
