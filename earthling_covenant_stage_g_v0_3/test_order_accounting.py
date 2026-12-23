"""Check that one approved hold is counted only once, whatever the order identifier."""
from fractions import Fraction as F
import unittest
from stage_f.coupling import ContinuityException
from tests.stage_f_fixtures import (PANEL, VOTES, APPEAL_VOTES, backed, commons, family, person, with_shock)


def holds(order_id):
    people = {n: (person(n.lower(), 2, 0, 0),) for n in "AB"}
    tree, x = family(commons(21), people)
    first = tree.run_round(1, with_shock(x, "root", F(-11, 4)))
    case = first.nodes["root"].open_cases[0].case_id
    ex = ContinuityException(loss_prevented=F(6, 5), finding="Prevent loss of 1.2",
                             evidence_digest="winter", attested_by="lab", independent=True,
                             necessary=True, review_votes=APPEAL_VOTES, review_panel=PANEL)
    tree.issue_panel_order(order_id, case, {("A", "a"): F(3, 5)}, "protect winter supply",
                           VOTES, PANEL, 2, 4, backed(tree, ex, "root"))
    out = []
    for r in (2, 3):
        rep = tree.run_round(r, with_shock(x, "root", F(-129, 40)))
        n = rep.nodes["root"]
        out.append((n.flow.step.opening_stock, n.delivered_total, n.kept_back,
                    dict(tree.state.nodes["root"].withheld_under)))
    return out


class OrderAccounting(unittest.TestCase):
    def test_control(self):
        self.assertEqual([step[:3] for step in holds("winter-order")],
                         [(21, F(3, 5), F(2, 5))] * 2)

    def test_order_label_does_not_change_deliveries(self):
        # A reserved identifier rejected before commitment is also a viable design.
        self.assertEqual([step[:3] for step in holds("loss:winter")],
                         [step[:3] for step in holds("winter-order")])


if __name__ == "__main__":
    for name in ("winter-order", "loss:winter"):
        print(name, holds(name), flush=True)
    unittest.main(verbosity=2)
