"""Open item (pre-existing, also in v0.17): inside one branch, a parent's ordinary order can pass on supply that a
child's exception records as kept back.

Two children share a root that can supply 3/2. A's exception keeps 1/4 of holder's 3/4 back against loss L. The root's
ordinary order gives holder 1/2 and receiver 1. With both applied, A's exception still records 1/4 kept back and
charges 1/4 to L, but the root extracts the full 3/2 and receiver gets 1: nothing was kept back. Amendment 4 does not
decide which order answers for holder's cut, so v0.18 leaves this unchanged.

Usage: PYTHONPATH=<release> python3 -B parent_absorbs_kept_back.py
"""
from fractions import Fraction as F
from stage_f.holon import CaseKind
from tests.stage_f_fixtures import PANEL, VOTES, backed, commons, family, got, person, with_shock
from stage_b.verification import PanelVote
from tests.test_gate_v13_loss_register import exc

def run(parent, hold):
    people = {'A': (person('holder', 2, 0, 0),), 'B': (person('receiver', 2, 0, 0),)}
    t, x = family(commons(20 + F(3, 2)), people, {n: commons(21) for n in people})
    data = with_shock(x, 'root', F(3, 2) - F(15, 4))
    for n in people:
        data = with_shock(data, n, F(3, 4) - (21 - F(3, 4)) * F(3, 16))
    opening = t.run_round(1, data)
    case = lambda n: next(c for c in opening.nodes[n].open_cases if c.kind in (CaseKind.TEMPORARY_SHORTAGE, CaseKind.STANDING_SHORTAGE))
    if hold:
        t.issue_panel_order('hold', case('A').case_id, {('A', 'holder'): F(1, 2)}, 'preservation', VOTES, PANEL, 2, 2,
                            backed(t, exc(5, 'winter', 'L'), 'A'))
    if parent:
        t.issue_panel_order('parent', case('root').case_id, {('A', 'holder'): F(1, 2), ('B', 'receiver'): F(1)},
                            'priority', tuple(PanelVote(n, True) for n in ('X1', 'X2')), PANEL | {'X1', 'X2'}, 2, 2)
    r = t.run_round(2, x)
    return dict(delivered=tuple(str(v) for v in got(r, 'A', 'B')), root_extraction=str(r.nodes['root'].flow.step.extraction),
                kept_back_A=str(r.nodes['A'].kept_back), loss=str(t.loss_usage('L')),
                applied={n: r.nodes[n].panel_order_applied for n in ('A', 'root')},
                aside={n: (r.nodes[n].panel_order_set_aside or '')[:80] for n in ('A', 'root')})

for parent, hold in ((False, False), (False, True), (True, False), (True, True)):
    print('parent order' if parent else 'no parent', '| A exception' if hold else '| no exception', run(parent, hold))
