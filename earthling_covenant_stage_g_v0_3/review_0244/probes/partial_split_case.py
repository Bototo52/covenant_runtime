"""Reproduce and explain the partial-split case found by partial_split.py (seed 2412, index 3995).

Usage: python3 -I -B partial_split_case.py <package root>
"""
import random
import sys
from fractions import Fraction as F
from types import SimpleNamespace

sys.path.insert(0, sys.argv[1])
from solver_properties import build                      # noqa: E402
from stage_f.coupling import preservation_fill            # noqa: E402
from stage_f.orders import Orders, Standing, ZERO         # noqa: E402


def case():
    rng = random.Random(2412)
    for i in range(3996):
        c = build(rng)
        caps = {n: F(rng.randint(1, 8), 4) for n in c.proposals}
    return c, caps


def solver(c, caps, log=None):
    def divide(asks, spent, kept):
        room = sum(c.auto.values()) - sum(spent.values()) - sum(kept.values())
        return preservation_fill(asks, (), [(list(asks), room)], {})

    class Logged(Orders):
        def _over_budget(self, uses, used):
            out = super()._over_budget(uses, used)
            if log is not None and not self._solo:
                log.append(({n: (str(u.cost), str(u.counted), str(self._solo_debit.get((n, u.loss), ZERO)),
                                 str(self._limit(n, u))) for n, u in uses.items()}, dict(out)))
            return out
    inside = {h: keys for h, keys in c.inside.items() if keys}
    return Logged(dict(c.anc), inside, dict.fromkeys(c.auto, F(2)), c.unconfirmed, dict(c.auto), divide,
                  dict(c.used), dict(caps), lambda *_: F(2))


def standing(c, names):
    return {n: Standing(SimpleNamespace(order_id=n, exception=True, loss_id=L), a, a)
            for n, (a, L) in c.proposals.items() if n in names}


def show(title, c, caps, names):
    log = []
    s = solver(c, caps, log)
    r = s.settle(standing(c, names), {})
    print(f'== {title}: orders {sorted(names)}')
    for i, (uses, out) in enumerate(log, 1):
        print(f'  joint group check {i}: (cost, joint counted, solo debit, governing limit) per order')
        for n, v in sorted(uses.items()):
            print(f'     {n:12s} {v}')
        for n, why in sorted(out.items()):
            print(f'     -> {n}: {why}')
    print('  applied', sorted(r.applied))
    for n, why in sorted(r.aside.items()):
        print('  aside', why)
    for loss in {u.loss for u in r.uses.values()}:
        total = sum((u.counted for u in r.uses.values() if u.loss == loss), ZERO)
        limits = [s._limit(n, u) for n, u in r.uses.items() if u.loss == loss]
        print(f'  loss {loss}: used {c.used[loss]} + counted {total} = {c.used[loss] + total}; '
              f'lowest governing limit {min(limits)}; strictly below: {c.used[loss] + total < min(limits)}')
    return r


def main():
    c, caps = case()
    print('ancestors', c.anc)
    print('auto', {f'{k[0]}:{k[1]}': str(v) for k, v in c.auto.items()})
    print('unconfirmed', sorted(f'{k[0]}:{k[1]}' for k in c.unconfirmed))
    print('used', {k: str(v) for k, v in c.used.items()})
    print('ceilings', {n: str(v) for n, v in caps.items()})
    for n, (a, L) in sorted(c.proposals.items()):
        print('proposal', n, L, {f'{k[0]}:{k[1]}': str(v) for k, v in a.items()})
    r = show('Shipped v0.24.3, all orders', c, caps, set(c.proposals))
    split = {n for n, why in r.aside.items() if 'disagree on its effective ceiling' in why}
    show('Re-settled without the orders split off for disagreement', c, caps, set(c.proposals) - split)


if __name__ == '__main__':
    main()
