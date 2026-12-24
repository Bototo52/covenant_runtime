"""Finding 1 at high stock: the round settles, and the root extracts more than its authorized supply.

Same three-child shape as probe_slack.py, scaled up. The root opens at stock 80, above the conservation target of
60, so its authorized supply is the maximum flow of 7.5 whatever the demand. Its floor of 20 is far away.

    root   stock 80, authorized 7.5
    A      stock 45/2, authorized 5/2: a1 needs 1, a2 needs 5/2, both all-or-nothing (A is short, so A can order)
    B      the same, with b1 and b2
    C      stock 28: c1 needs 3, all-or-nothing

Automatic division: a1 1, b1 1, c1 3. a2 and b2 do not fit in their own commons, so 5/2 of the root's 15/2 is
unused. Each sibling order moves its holon's preservation from the small claim to the large one, needing 3/2 more
from the root. Either alone fits (13/2). Together they need 3 more, and only 5/2 is there: 8 against 15/2.

Usage: PYTHONPATH=<release>:<this folder> python3 -B probe_high_stock.py
"""
from fractions import Fraction as F
import probe_slack as P

P.ROOT, P.CHILD, P.C_STOCK = F(60), F(5, 2), F(8)
P.SMALL, P.LARGE, P.C_NEED = F(1), F(5, 2), F(3)
P.TARGET.update({'root': F(80), 'A': F(45, 2), 'B': F(45, 2), 'C': F(28)})


def run(active=('A', 'B'), seq='AB'):
    """probe_slack.run plus each commons' authorized supply and what it actually paid out."""
    captured = {}
    real_run_round = P.family.__globals__['HolonTree'].run_round

    def spy(self, rnd, data):
        rep = real_run_round(self, rnd, data)
        captured[rnd] = rep
        return rep

    P.family.__globals__['HolonTree'].run_round = spy
    try:
        out = P.run(active, seq)
    finally:
        P.family.__globals__['HolonTree'].run_round = real_run_round
    rep = captured[2]
    out['authorized'] = {n: rep.nodes[n].flow.plan.preservation_capacity for n in P.TARGET}
    out['preservation_paid'] = {n: rep.nodes[n].flow.preservation_paid for n in P.TARGET}
    out['over_authorized'] = {n: rep.nodes[n].flow.preservation_paid - rep.nodes[n].flow.plan.preservation_capacity
                              for n in P.TARGET
                              if rep.nodes[n].flow.preservation_paid > rep.nodes[n].flow.plan.preservation_capacity}
    out['plan_source'] = {n: rep.nodes[n].flow.plan.source.value for n in P.TARGET}
    return out


if __name__ == '__main__':
    for active in ((), ('A',), ('B',), ('A', 'B')):
        for seq in ('AB', 'BA'):
            print('orders:', '+'.join(active) or 'none', ' filing order:', seq)
            try:
                print(P.show(run(active, seq)))
            except Exception as e:                       # the round could not be settled at all
                print(f'    ROUND NOT SETTLED: {type(e).__name__}: {e}')


# Variant: C files a second, larger all-or-nothing claim, so the root's demand exceeds its authorized 15/2. The root's
# plan is then "short" rather than "ordinary", which skips the Rule B refill that fails in the setting above.
#   C   stock 80 (authorized 15/2): c1 needs 3, c2 needs 4. Root demand 1 + 1 + 7 = 9.
#   Automatic division: a1 1, b1 1, c1 3 (5 in all); c2 no longer fits, so 5/2 is unused.
#   Both orders: 5/2 + 5/2 + 3 = 8 against 15/2.
from tests.stage_f_fixtures import family, commons, person, with_shock


def build_short(shocks=None, root_reserve=0, root_cap=0):
    people = {'A': (person('a1', P.SMALL, 0, 0, True), person('a2', P.LARGE, 0, 0, True)),
              'B': (person('b1', P.SMALL, 0, 0, True), person('b2', P.LARGE, 0, 0, True)),
              'C': (person('c1', 3, 0, 0, True), person('c2', 4, 0, 0, True))}
    local = {'A': commons(20 + P.CHILD), 'B': commons(20 + P.CHILD), 'C': commons(80)}
    t, x = family(commons(20 + P.ROOT, reserve=root_reserve, cap=root_cap), people, local)
    data = dict(x)
    for n, v in (shocks or {}).items():
        data = with_shock(data, n, v)
    return t, x, data


def run_short(active=('A', 'B'), seq='AB', root_reserve=0, root_cap=0):
    keep_build, keep_c = P.build, P.TARGET['C']
    P.build = lambda shocks=None: build_short(shocks, root_reserve, root_cap)
    P.TARGET['C'] = F(80)
    try:
        return run(active, seq)
    finally:
        P.build, P.TARGET['C'] = keep_build, keep_c


if __name__ == '__main__':
    for reserve, cap in ((0, 0), (2, 5)):
        for active in ((), ('A',), ('B',), ('A', 'B')):
            print(f'short-plan variant, root reserve {reserve} of {cap}; orders:', '+'.join(active) or 'none')
            try:
                print(P.show(run_short(active, 'AB', reserve, cap)))
            except Exception as e:
                print(f'    ROUND NOT SETTLED: {type(e).__name__}: {e}')
