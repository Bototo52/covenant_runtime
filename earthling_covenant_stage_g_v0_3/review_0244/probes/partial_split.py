"""C11-class probe for partial disagreement splits.

v0.24.3 defers the remaining orders on a loss to re-settlement only when EVERY eligible order on that loss
splits off for disagreement (Amendment 6.4, sentence 2). When only SOME split, the rest are judged in the same
pass using counted shares from a joint settlement that still includes the departing orders.

This probe compares the shipped solver with a variant that defers the rest whenever any order on that loss splits
for disagreement, and reports trees where the final outcome differs. It changes nothing in the package.

Usage: python3 -I -B partial_split.py <package root> <cases> <seed> [<cases> <seed> ...]
"""
import random
import sys
from collections import Counter
from fractions import Fraction as F
from types import SimpleNamespace

sys.path.insert(0, sys.argv[1])
from solver_properties import build                      # noqa: E402
from stage_f.coupling import preservation_fill            # noqa: E402
from stage_f.orders import Orders, Standing, ZERO         # noqa: E402

STATS = Counter()


class Instrumented(Orders):
    """Shipped rule, plus a record of same-pass partial splits."""
    general = False

    def _over_budget(self, uses, used):
        by_loss = {}
        for n, use in uses.items():
            by_loss.setdefault(use.loss, []).append((n, use))
        out = {}
        for loss, group in by_loss.items():
            active = [(n, u) for n, u in group if self._solo_debit.get((n, loss), ZERO) > ZERO] or group
            split = {n for n, u in active for m, o in active
                     if self.ceilings[u.order_id] != self.ceilings[o.order_id] and not self._related(n, m)}
            if split and not self._solo:
                STATS['passes with a split'] += 1
                if any(n not in split for n, _ in active): STATS['passes with split and eligible survivors'] += 1
                if any(n not in split for n, _ in group): STATS['passes with split and any survivors'] += 1
            for n in split:
                out[n] = f"competing orders for loss {loss!r} disagree on its effective ceiling; referred for review"
            rest = [(n, u) for n, u in group if n not in split]
            active_rest = [(n, u) for n, u in active if n not in split]
            if self.general and split:
                continue                                  # every survivor waits for re-settlement
            together = sum((u.counted for _, u in rest), ZERO)
            if rest and not used.get(loss, ZERO) + together < min(self._limit(n, u) for n, u in rest):
                if split and active_rest and not self._solo:
                    self.same_pass_partial = True
                for n, _ in active_rest:
                    out[n] = f"combined debits for loss {loss!r} reach or exceed its ceiling; referred for review"
        return out


def solve(c, limits, general):
    def divide(asks, spent, kept):
        room = sum(c.auto.values()) - sum(spent.values()) - sum(kept.values())
        return preservation_fill(asks, (), [(list(asks), room)], {})
    inside = {h: keys for h, keys in c.inside.items() if keys}
    s = Instrumented(dict(c.anc), inside, dict.fromkeys(c.auto, F(2)), c.unconfirmed, dict(c.auto), divide,
                     dict(c.used), dict(limits), lambda *_: F(2))
    s.general, s.same_pass_partial = general, False
    orders = {n: Standing(SimpleNamespace(order_id=n, exception=True, loss_id=L), a, a)
              for n, (a, L) in c.proposals.items()}
    return s, s.settle(orders, {})


def main():
    root, pairs = sys.argv[1], sys.argv[2:]
    examples = []
    for i in range(0, len(pairs), 2):
        cases, seed = int(pairs[i]), int(pairs[i + 1])
        rng = random.Random(seed)
        for idx in range(cases):
            c = build(rng)
            caps = {n: F(rng.randint(1, 8), 4) for n in c.proposals}
            s1, r1 = solve(c, caps, False)
            STATS['trees'] += 1
            if not s1.same_pass_partial:
                continue
            STATS['same-pass partial split'] += 1
            s2, r2 = solve(c, caps, True)
            if set(r1.applied) != set(r2.applied) or r1.paid != r2.paid:
                STATS['outcome differs'] += 1
                gained = sorted(set(r2.applied) - set(r1.applied))
                lost = sorted(set(r1.applied) - set(r2.applied))
                if len(examples) < 5:
                    examples.append((seed, idx, gained, lost, {n: str(v) for n, v in caps.items()},
                                     {n: r1.aside[n] for n in gained}))
    print(dict(STATS))
    for e in examples:
        print('seed', e[0], 'index', e[1], 'applied only if survivors wait:', e[2], 'applied only same-pass:', e[3])
        print('   limits', e[4])
        for n, why in e[5].items():
            print('   shipped reason for', n, '->', why)


if __name__ == '__main__':
    main()
