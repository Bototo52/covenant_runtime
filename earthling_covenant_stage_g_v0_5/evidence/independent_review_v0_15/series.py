"""Matched histories. Test an unchanged shortage for 10 more rounds after the first cut."""
from fractions import Fraction as F
from stage_b.verification import PanelVote
from tests.stage_f_fixtures import (Holon, HolonTree, NodeRoundInput, person, recognize, commons,
                                    got, with_shock)
from stage_f.holon import CaseKind
import csv, sys


def replay(mode, end, shocks):
    mid = Holon('mid', (Holon('A'), Holon('B')), commons(F(43, 2)))
    t = HolonTree(Holon('root', (mid, Holon('C')), commons(F(43, 2))))
    inputs = {n: NodeRoundInput((person(n.lower(), 2, 0, 0),)) for n in 'ABC'}
    recognize(t, inputs)
    roster = frozenset('MNOPQRSTUV')

    def panel(ids):
        return tuple(PanelVote(i, True) for i in ids)

    def order(node, amounts, ids, last):
        oid = f'{node}-{r}'
        terms = {(n, n.lower()): x for n, x in zip('ABC', amounts)}
        t.issue_panel_order(oid, cases[node], terms, 'preservation', panel(ids), roster, r, last)

    def review(c):
        t.complete_review(c.case_id, 'independent review', panel('ST'), roster)

    for r in range(1, end+1):
        if r == 2:
            order('root', [F(5,16), F(5,16), F(7,8)], 'MN', 2)
        if r >= 3:
            for case, _ in t.review_queue():
                if case.kind == CaseKind.REALLOCATION_CUT and (case.node_id == 'A' or mode == 'reviewed'):
                    review(case)
            if mode == 'single':
                order('root', [F(5,16), F(5,16), F(7,8)], 'OP', r)
            if mode in ('pair','reviewed') or (mode == 'lasting' and r == 3):
                last = end if mode == 'lasting' else r
                order('root', [F(1,5), F(1,2), F(4,5)], 'OP', last)
                order('mid', [F(1,5), F(1,5)], 'UV', last)
        q = shocks.get(r, F(0))
        data = with_shock(with_shock(inputs,'mid',q),'root',F(-9,4))
        rep = t.run_round(r, data)
        if r == 1:
            cases = {n: rep.nodes[n].open_cases[0].case_id for n in ('root','mid')}
        assert all(rep.nodes[n].flow.step.opening_stock == F(43,2) for n in cases)
        assert t.run_round(r, data) is rep and not t.problems(t.checkpoint())
        a,b,c = got(rep,*'ABC')
        assert a+b+c == F(3,2)
        late = any(k.node_id == 'B' and k.kind == CaseKind.REALLOCATION_CUT and overdue
                   for k,overdue in t.review_queue())
        yield (mode,r,a,b,c,late,rep.nodes['root'].panel_order_applied,rep.nodes['mid'].panel_order_applied)


def history(mode, end=12):
    # Size the next closing shock from the actual delivery in a throwaway replay.
    # Earlier rounds are rerun with their balancing shocks before the following decision.
    shocks = {}
    for r in range(1,end):
        row = list(replay(mode, r, shocks))[-1]
        u = row[2] + row[3]
        shocks[r] = u - (F(43,2)-u)*F(3,16)
    yield from replay(mode, end, shocks)


if __name__ == '__main__':
    with open(sys.argv[1],'w',newline='') as f:
        out = csv.writer(f)
        out.writerow(['mode','round','A','B','C','B_overdue','root_order','mid_order'])
        for name in ['ordinary','single','pair','lasting','reviewed']:
            rows = list(history(name))
            out.writerows(rows)
            print(name,'B total rounds 3-12',sum(row[3] for row in rows[2:]),'overdue',sum(row[5] for row in rows[2:]))
