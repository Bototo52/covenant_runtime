"""Randomized check with per-order ceilings on one loss (the bundled checker uses one ceiling per loss).

Property: after settlement, for every loss L and every applied order n with a use on L,
prior[L] + sum of counted debits of applied orders on L < n's own ceiling.
Usage: PYTHONPATH=<tree> python3 -B eff_ceiling_props.py <generator_dir> <cases> <seed>
"""
import random
import sys
from collections import Counter
from fractions import Fraction as F
from types import SimpleNamespace

sys.path.append(sys.argv[1])          # only for the random tree generator
import solver_properties as gen          # noqa: E402
from stage_f.coupling import preservation_fill  # noqa: E402
from stage_f.orders import Orders, Standing     # noqa: E402

Q = F(1, 4)


def main():
    cases, seed = int(sys.argv[2]), int(sys.argv[3])
    rng = random.Random(seed)
    viol, spared_viol, total = 0, 0, Counter()
    first = None
    for i in range(cases):
        c = gen.build(rng)
        if not c.proposals:
            continue
        ceilings = {h: max(Q, c.ceiling[loss] + Q * rng.choice([-2, -1, 0, 0, 1, 2]))
                    for h, (_, loss) in c.proposals.items()}
        supply = sum(c.auto.values())

        def divide(asks, spent, kept):
            return preservation_fill(asks, (), [(list(asks), supply - sum(spent.values()) - sum(kept.values()))], {})

        s = Orders(c.anc, c.inside, {k: F(2) for k in c.auto}, c.unconfirmed, c.auto, divide, dict(c.used),
                   ceilings, lambda *_: F(2))
        try:
            r = s.settle({h: Standing(SimpleNamespace(order_id=h, exception=True, loss_id=loss), a, a)
                          for h, (a, loss) in c.proposals.items()}, {})
        except Exception as e:  # noqa: BLE001
            total['crash'] += 1
            continue
        total['cases'] += 1
        bad = False
        for L in c.losses:
            on = [n for n in r.applied if n in r.uses and r.uses[n].loss == L]
            used = c.used[L] + sum((r.uses[n].counted for n in on), F(0))
            for n in on:
                if not used < ceilings[n]:
                    bad = True
                    solo = getattr(s, '_solo_debit', None)
                    if solo is not None and not solo.get((n, L)):
                        spared_viol += 1
                    if first is None:
                        first = (i, L, n, str(used), str(ceilings[n]), sorted(r.applied))
        viol += bad
    print(f"seed {seed}: {dict(total)}; cases with an applied order whose own ceiling is reached by its loss's "
          f"cumulative use: {viol}; of which violating order has zero solo debit: {spared_viol}; first: {first}")


if __name__ == '__main__':
    main()
