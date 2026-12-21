"""Does the v0.17 ceiling-disagreement rule also refer nested (parent and child) orders on one loss?

Gate v1.3 Decision 3 sets aside *sibling* orders that disagree on a loss's ceiling. v0.17 groups every active
exception by loss, nested ones included. This uses the nested setup of test_v06_interactions.overlapping_orders:
mid and root both govern the same missed 2/5 of A's and B's deliveries, counted once against loss "winter".

Before any order is filed, the ceiling of "winter" is raised from 6/5 to 2, effective from round 3, by a panel
that does or does not share a member with mid's order panel. Room under either ceiling stays ample: the loss is
debited 2/5 per round, so 4/5 after two rounds.

Usage: PYTHONPATH=<release> python3 -B probe_nested_ceiling.py
"""
from fractions import Fraction as F
from stage_b.verification import PanelVote
from stage_f.coupling import ContinuityException
from stage_f.holon import CaseKind
from tests.stage_f_fixtures import (
    APPEAL_VOTES, FRESH_VOTES, PANEL, REGISTRAR_VOTES, VOTES, Holon, HolonTree, NodeRoundInput,
    backed, commons, got, person, recognize, with_shock,
)

ROSTER = PANEL | {'Q1', 'Q2'}
AMENDERS = {'overlaps mid panel': (PanelVote('P1', True), PanelVote('Q1', True)),
            'independent panel': (PanelVote('Q1', True), PanelVote('Q2', True))}


def exception():
    return ContinuityException(F(6, 5), 'Prevent loss of continuity within this holon', 'winter', 'lab', True, True,
                               APPEAL_VOTES, PANEL, loss_id='winter')


def run(amendment):
    mid = Holon('mid', (Holon('A'), Holon('B')), commons(21))
    tree = HolonTree(Holon('root', (mid, Holon('C')), commons(21)))
    x = {n: NodeRoundInput((person(n.lower(), 2, 0, 0, n == 'C'),)) for n in 'ABC'}
    recognize(tree, x)

    def shocks(q):
        return with_shock(with_shock(x, 'root', q), 'mid', q)

    first = tree.run_round(1, shocks(F(-11, 4)))
    tree.register_loss('winter', F(6, 5), 'preservation units', 'a greater loss', ('winter',), 2, 'root', 'lab', True,
                       REGISTRAR_VOTES, PANEL)
    if amendment:
        tree.amend_loss_ceiling('winter', F(2), 'revised estimate', AMENDERS[amendment], ROSTER, 3)
    for node, votes in (('mid', VOTES), ('root', FRESH_VOTES)):
        case = next(c for c in first.nodes[node].open_cases if c.kind == CaseKind.TEMPORARY_SHORTAGE)
        tree.issue_panel_order('order-' + node, case.case_id, {('A', 'a'): F(3, 5)}, 'continuity in ' + node,
                               votes, PANEL, 2, 3, backed(tree, exception(), node))
    rows = []
    for rnd in (2, 3):
        inp = shocks(F(-129, 40))
        r = tree.run_round(rnd, inp)
        assert tree.run_round(rnd, inp) is r and not tree.problems(tree.checkpoint())
        rows.append((rnd, tuple(str(v) for v in got(r, 'A', 'B', 'C')), str(tree.loss_usage('winter')),
                     {n: r.nodes[n].panel_order_applied for n in ('mid', 'root')},
                     {n: (r.nodes[n].panel_order_set_aside or '')[:90] for n in ('mid', 'root')}))
    return rows


if __name__ == '__main__':
    for amendment in (None, 'independent panel', 'overlaps mid panel'):
        print('ceiling raise:', amendment or 'none')
        for row in run(amendment):
            print('   ', row)
