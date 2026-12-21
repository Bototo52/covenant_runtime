"""Candidate checks for Stage F v0.18 using public round and order methods.
Run with PYTHONPATH=. from the release root. No prior review kit required.
"""
from fractions import Fraction as F
import unittest
from stage_b.verification import PanelVote
from stage_f.coupling import ContinuityException
from stage_f.holon import SHORTAGES, CaseKind
from tests.stage_f_fixtures import (
    APPEAL_VOTES, FRESH_VOTES, PANEL, REGISTRAR_VOTES, VOTES, Holon, HolonTree,
    NodeRoundInput, backed, commons, family, got, person, recognize, review_cuts, with_shock,
)


def opening_case(report, n):
    return next(c.case_id for c in report.nodes[n].open_cases if c.kind in SHORTAGES)


def pair(names):
    return tuple(PanelVote(n, True) for n in names)


def register(t, overlap):
    t.register_loss('winter', F(6, 5), 'preservation units', 'avoidable continuity loss',
                    ('doc',), 2, 'root', 'lab', True, REGISTRAR_VOTES, PANEL)
    voters = ('P1', 'Q1') if overlap else ('Q2', 'Q1')
    t.amend_loss_ceiling('winter', F(2), 'new estimate', pair(voters), PANEL | {'Q1','Q2'}, 3)


def exception():
    return ContinuityException(F(6, 5), 'avoid loss of continuity', 'doc', 'lab', True,
                               True, APPEAL_VOTES, PANEL, loss_id='winter')


def nested(overlap=True, debit=F(3, 5), reverse=False):
    mid = Holon('mid', (Holon('A'), Holon('B')), commons(21))
    t = HolonTree(Holon('root', (mid, Holon('C')), commons(21)))
    x = {n: NodeRoundInput((person(n.lower(), 2, 0, 0, n == 'C'),)) for n in 'ABC'}
    recognize(t, x)
    def play(rnd, take):
        q = take - (21 - take)*F(3, 16)
        data = with_shock(with_shock(x, 'root', q), 'mid', q)
        return checked(t, rnd, data)
    first = play(1, F(1))
    register(t, overlap)
    orders = [('mid', VOTES), ('root', FRESH_VOTES)]
    for n, votes in orders[::-1] if reverse else orders:
        t.issue_panel_order('order-'+n, opening_case(first,n), {('A','a'):1-debit}, 'continuity',
                            votes, PANEL, 2, 3, backed(t, exception(), n))
    second = play(2, 1-debit)
    before = t.loss_usage('winter')
    review_cuts(t)
    third = play(3, 1-debit)
    return got(second, 'A','B'), before, got(third, 'A','B'), t.loss_usage('winter'), flags(third, ('mid','root'))


def branches(overlap=True, seq='ABR'):
    t, x = family(commons(22), {n:(person(n.lower(), 3, 0, 0, n=='C'),) for n in 'ABC'},
                  {n:commons(21) for n in 'AB'})
    def play(rnd, take):
        data = with_shock(x, 'root', 2*take - (22-2*take)*F(3,16))
        for n in 'AB':
            data = with_shock(data, n, take-(21-take)*F(3,16))
        return checked(t, rnd, data)
    first = play(1, F(1))
    register(t, overlap)
    for letter in seq:
        if letter == 'R':
            # An ordinary parent instruction. Any unassigned amount is redistributed.
            t.issue_panel_order('parent', opening_case(first,'root'),
                                {(n,n.lower()): F(4,5) for n in 'AB'}, 'priority',
                                pair(('X1','X2')), PANEL | {'X1','X2'}, 2, 3)
        else:
            n = letter
            t.issue_panel_order('order-'+n, opening_case(first,n), {(n,n.lower()): F(4,5)},
                                'continuity', VOTES if n=='A' else FRESH_VOTES, PANEL, 2, 3, exception())
    second = play(2, F(1) if seq == "R" else F(4,5))
    before = t.loss_usage('winter')
    review_cuts(t)
    third = play(3, F(4,5))
    referrals = {c.node_id for c,_ in t.review_queue() if c.kind == CaseKind.ORDER_SET_ASIDE}
    return (got(second,'A','B'), before, flags(second, ('A','B','root')),
            got(third,'A','B'), t.loss_usage('winter'), flags(third, ('A','B','root')), referrals)


def flags(r, nodes):
    return tuple(bool(r.nodes[n].panel_order_applied) for n in nodes)


def checked(t, rnd, data):
    report = t.run_round(rnd, data)
    cp = t.checkpoint()
    if (t.run_round(rnd, data) != report or t.checkpoint()!=cp or t.problems(cp)
            or any(s.flow and not s.flow.step.conservation_holds() for s in report.nodes.values())):
        raise AssertionError('retry, checkpoint or conservation failure')
    return report


def supply(short, reserve, seq):
    stocks = {'root':F(80), 'A':F(45,2), 'B':F(45,2), 'C':F(80 if short else 28)}
    def build():
        claims = {n:(person(n+'1',1,0,0,True), person(n+'2',F(5,2),0,0,True)) for n in 'AB'}
        claims['C'] = tuple(person('C'+str(q),q,0,0,True) for q in ((3,4) if short else (3,)))
        return family(commons(80, reserve=reserve, cap=5 if reserve else 0),
                      claims, {n: commons(stocks[n]) for n in 'ABC'})
    # Use a disposable tree to select closing shocks. No shocks in the round under test.
    trial, inp = build()
    base = checked(trial,1,inp)
    t,x = build()
    data = x
    for n,v in stocks.items():
        data = with_shock(data, n, v - base.nodes[n].flow.step.closing_stock)
    first = checked(t,1,data)
    for n in seq:
        t.issue_panel_order('order-'+n, opening_case(first,n), {(n,n+'2'): F(5,2)},
                            'priority', VOTES if n=='A' else FRESH_VOTES, PANEL, 2, 2)
    report = checked(t,2,x)
    for n, stock in stocks.items():
        if report.nodes[n].flow.step.opening_stock != stock:
            raise AssertionError('wrong opening stock')
    referred = {c.node_id for c,_ in t.review_queue() if c.kind == CaseKind.ORDER_SET_ASIDE}
    return report, referred


class Scope(unittest.TestCase):
    def test_nested_limit_reached(self):
        for reverse in (False, True):
            with self.subTest(reverse=reverse):
                first, used, paid, after, applied = nested(reverse=reverse)
                self.assertEqual((first,used), ((F(2,5),0),F(3,5)))
                self.assertEqual((paid,after), ((F(1,2),F(1,2)),used))

    def test_nested_below_lower_limit(self):
        first, used, paid, after, applied = nested(debit=F(2,5))
        self.assertEqual((first,used),((F(3,5),0),F(2,5)))
        self.assertEqual((paid,after,applied),(first,F(4,5),(True,True)))

    def test_independent_raise_removes_old_limit(self):
        first, used, paid, after, applied = nested(overlap=False)
        self.assertEqual((first,used),((F(2,5),0),F(3,5)))
        self.assertEqual((paid,after,applied),(first,F(6,5),(True,True)))

    def test_ordinary_parent_alone_redistributes(self):
        first,used,active,paid,after,applied,refs = branches(seq='R')
        self.assertEqual((first,used,active),((1,1),0,(False,False,True)))
        self.assertEqual((paid,after,applied,refs),(first,0,active,set()))

    def test_parent_cannot_hide_mixed_siblings(self):
        for order in ('ABR','RBA'):
            with self.subTest(order=order):
                first,used,active,paid,after,applied,refs = branches(seq=order)
                self.assertEqual((first,used,active),((F(4,5),)*2,F(2,5),(True,)*3))
                self.assertEqual((paid,after,applied,refs),((1,1),used,(False,False,True),{'A','B'}))

    def test_compatible_orders_under_parent(self):
        first,used,active,paid,after,applied,refs = branches(overlap=False)
        self.assertEqual((first,used,active),((F(4,5),)*2,F(2,5),(True,)*3))
        self.assertEqual((paid,after,applied,refs),(first,F(4,5),active,set()))


class Funding(unittest.TestCase):
    def verify(self, short, reserve, seq, expected, draw, applied, refs):
        r, referrals = supply(short, reserve, seq)
        for node in r.nodes.values():
            f = node.flow
            self.assertLessEqual(f.preservation_paid, f.plan.preservation_capacity)
            self.assertLessEqual(f.step.reserve_draw, f.plan.reserve_draw)
            self.assertGreaterEqual(f.refill, 0)
        root = r.nodes['root'].flow
        self.assertEqual(root.plan.ordinary, F(15,2))
        self.assertEqual(root.plan.exception, 0)
        self.assertEqual(root.step.reserve_draw, draw)
        self.assertEqual(root.step.extraction, sum(expected)-draw)
        self.assertEqual(root.preservation_paid, sum(expected))
        self.assertEqual((got(r,*'ABC'),flags(r, 'AB'), referrals), (expected,applied,refs))

    def test_single_order_controls(self):
        for short in (True,False):
            for seq in ('A','B'):
                with self.subTest(short=short,seq=seq):
                    self.verify(short,0,seq,tuple(F(5,2) if n==seq else 1 for n in 'AB')+(3,),
                                0, (seq=='A',seq=='B'),set())

    def test_ordinary_no_negative_refill(self):
        for seq in ('AB','BA'):
            with self.subTest(seq=seq):
                self.verify(False,0,seq,(1,1,3),0,(False,False),set('AB'))

    def test_short_no_overdraft(self):
        for seq in ('AB','BA'):
            with self.subTest(seq=seq):
                self.verify(True,0,seq,(1,1,3),0,(False,False),set('AB'))

    def test_authorized_reserve_covers_gap(self):
        for seq in ('AB','BA'):
            with self.subTest(seq=seq):
                self.verify(True,2,seq,(F(5,2),F(5,2),3),F(1,2),(True,True),set())


if __name__ == '__main__':
    unittest.main(verbosity=2)
