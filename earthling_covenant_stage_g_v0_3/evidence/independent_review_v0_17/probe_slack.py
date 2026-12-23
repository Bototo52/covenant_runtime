"""Two sibling orders each claim the same root slack once every subtree is solved against the automatic division.

Three children share a root commons. The automatic division serves all-or-nothing claims smallest first, so it
can leave root supply unused that no remaining whole claim fits into:

    root   opens at stock 20 + 9/10, able to supply 9/10
    A      opens at 20 + 3/5 (supplies 3/5): a1 needs 3/10, a2 needs 1/2, both all-or-nothing
    B      the same, with b1 and b2
    C      opens at 21: c1 needs 1/2, all-or-nothing

Automatic division: a1 3/10, b1 3/10, then a2, b2 and c1 no longer fit, so 3/10 of the root's supply is unused.
A's ordinary order moves A's preservation from a1 to a2, which needs 1/5 more from the root. B's order does the
same in B. Either order alone fits. Together they need 2/5 more than the automatic division, and only 3/10 is there.

Usage: PYTHONPATH=<release> python3 -B probe_slack.py
"""
from fractions import Fraction as F
from tests.stage_f_fixtures import family, commons, person, with_shock, got, VOTES, FRESH_VOTES, PANEL
from stage_f.holon import CaseKind

ROOT, CHILD, C_STOCK = F(9, 10), F(3, 5), F(1)
SMALL, LARGE, C_NEED = F(3, 10), F(1, 2), F(1, 2)
PANELS = {'A': VOTES, 'B': FRESH_VOTES}


def build(shocks=None):
    people = {'A': (person('a1', SMALL, 0, 0, True), person('a2', LARGE, 0, 0, True)),
              'B': (person('b1', SMALL, 0, 0, True), person('b2', LARGE, 0, 0, True)),
              'C': (person('c1', C_NEED, 0, 0, True),)}
    local = {'A': commons(20 + CHILD), 'B': commons(20 + CHILD), 'C': commons(20 + C_STOCK)}
    t, x = family(commons(20 + ROOT), people, local)
    data = dict(x)
    for n, v in (shocks or {}).items():
        data = with_shock(data, n, v)
    return t, x, data


TARGET = {'root': 20 + ROOT, 'A': 20 + CHILD, 'B': 20 + CHILD, 'C': 20 + C_STOCK}


def calibrated():
    """Closing shocks in round 1 that make round 2 open at the TARGET stocks."""
    t, _, data = build()
    rep = t.run_round(1, data)
    return {n: TARGET[n] - rep.nodes[n].flow.step.closing_stock for n in TARGET}


def run(active=('A', 'B'), seq='AB'):
    t, x, data = build(calibrated())
    opening = t.run_round(1, data)
    for n in seq:
        if n not in active:
            continue
        case = next(c for c in opening.nodes[n].open_cases if c.kind == CaseKind.TEMPORARY_SHORTAGE)
        lo, hi = f'{n.lower()}1', f'{n.lower()}2'
        t.issue_panel_order(f'ord{n}', case.case_id, {(n, lo): F(0), (n, hi): LARGE}, 'preservation',
                            PANELS[n], PANEL, 2, 2, None)
    rep = t.run_round(2, x)
    assert t.run_round(2, x) is rep
    step = {n: rep.nodes[n].flow.step for n in TARGET}
    return {
        'opening_stock': {n: s.opening_stock for n, s in step.items()},
        'awards': {n: {e: a.preservation for e, a in rep.nodes[n].awards.items()} for n in ('A', 'B', 'C')},
        'delivered': got(rep, 'A', 'B', 'C'),
        'extraction': {n: s.extraction for n, s in step.items()},
        'post_extraction_stock': {n: s.post_extraction_stock for n, s in step.items()},
        'floor_breach': {n: s.external_floor_breach for n, s in step.items()},
        'applied': {n: rep.nodes[n].panel_order_applied for n in ('A', 'B')},
        'set_aside': {n: rep.nodes[n].panel_order_set_aside for n in ('A', 'B')},
        'conservation': all(s.conservation_holds() for s in step.values()),
        'ledger_problems': t.problems(t.checkpoint()),
    }


def show(d):
    def fmt(v):
        if isinstance(v, F):
            return str(v)
        if isinstance(v, dict):
            return '{' + ', '.join(f'{k}: {fmt(w)}' for k, w in v.items()) + '}'
        if isinstance(v, tuple):
            return '(' + ', '.join(fmt(w) for w in v) + ')'
        return repr(v)
    return '\n'.join(f'    {k:22} {fmt(v)}' for k, v in d.items())


if __name__ == '__main__':
    for active in ((), ('A',), ('B',), ('A', 'B')):
        for seq in ('AB', 'BA'):
            print('orders:', '+'.join(active) or 'none', ' filing order:', seq)
            try:
                print(show(run(active, seq)))
            except Exception as e:                       # the round could not be settled at all
                print(f'    ROUND NOT SETTLED: {type(e).__name__}: {e}')


def recovery():
    """After the failed round: is the tree unchanged, does a retry fail again, and what lets it settle?"""
    from stage_f.coupling import InvariantError
    t, x, data = build(calibrated())
    opening = t.run_round(1, data)
    for n in 'AB':
        case = next(c for c in opening.nodes[n].open_cases if c.kind == CaseKind.TEMPORARY_SHORTAGE)
        t.issue_panel_order(f'ord{n}', case.case_id, {(n, f'{n.lower()}1'): F(0), (n, f'{n.lower()}2'): LARGE},
                            'preservation', PANELS[n], PANEL, 2, 4, None)
    before = t.checkpoint()
    out = []
    for attempt in (1, 2):
        try:
            t.run_round(2, x)
            out.append(f'attempt {attempt}: settled')
        except InvariantError as e:
            out.append(f'attempt {attempt}: InvariantError: {e}')
    out.append(f'round still {t.state.round_num}; checkpoint unchanged: {t.checkpoint() == before}; '
               f'ledger problems: {t.problems(t.checkpoint())}')
    t.withdraw_order('ordB', 'make room for the sibling order', FRESH_VOTES, PANEL)
    rep = t.run_round(2, x)
    out.append('after withdrawing ordB: round 2 settled, applied '
               f'{ {n: rep.nodes[n].panel_order_applied for n in "AB"} }, delivered {[str(v) for v in got(rep, "A", "B", "C")]}')
    return out


if __name__ == '__main__':
    print('recovery')
    for line in recovery():
        print('   ', line)
