"""Extra coverage for three source edits that the shipped detection sweep missed."""
from fractions import Fraction as F
import unittest
from tests.stage_f_fixtures import (family, commons, person, with_shock, got,
                                    NodeRoundInput, backed, PANEL, VOTES)
from tests.test_gate_v13_loss_register import exc


def switch(excused=False, invalid=False):
    t, x = family(commons(21), {i: (person(i.lower(), 2, 0, 0),) for i in 'AB'})
    first = t.run_round(1, with_shock(x,'root', F(-11,4)))
    terms = {('A','a'): F(1,2) if excused else F(3,5), ('B','b'): F(1,10) if excused else F(2,5)}
    authority = backed(t, exc(5, 'doc', 'doc'), 'root', last=6) if excused else None
    t.issue_panel_order('order', first.nodes['root'].open_cases[0].case_id, terms,
                        'preservation', VOTES, PANEL, 2, 6, authority)
    last = 4 if excused else 3
    for r in range(2,last):
        q = F(-129,40) if excused else F(-11,4)  # post-harvest 20.4 or 20 and G(x) = 3x/16
        rep = t.run_round(r, with_shock(x,'root',q))
        assert got(rep,'B')[0] == terms['B','b']
    # B previously lost. Now A would lose and B would meet or beat its ordinary share.
    small = F(1,20) if invalid else (F(1,5) if excused else F(1))
    rep = t.run_round(last, {**x, 'B': NodeRoundInput((person('b',small,0,0),))})
    assert rep.nodes['root'].flow.step.opening_stock==21
    assert not t.problems(t.checkpoint())
    return got(rep,'A','B'), rep.nodes['root'].panel_order_set_aside


class ClockEdges(unittest.TestCase):
    def test_same_order_overdue_even_after_claimant_changes(self):
        self.assertEqual(switch()[0], (F(2,3),F(1,3)))

    def test_earliest_exception_cut_even_after_claimant_changes(self):
        self.assertEqual(switch(excused=True)[0], (F(10,11),F(1,11)))

    def test_overdue_reason_survives_a_second_invalidity(self):
        # Optional diagnostic priority. The gate requires a pause but does not specify
        # precedence of the displayed reasons if two independent checks fail.
        awards,reason = switch(invalid=True)
        self.assertEqual(awards, (F(40,41),F(1,41)))
        self.assertIn('overdue',reason)


if __name__=='__main__':
    unittest.main(verbosity=2)
