"""Randomized property test of the Stage F v0.24 order solver (stage_f/orders.py).

Run from an extracted v0.24 root:  PYTHONPATH=. python3 -B solver_properties.py [cases] [seed]

Random trees of up to three tiers, with exception orders that reallocate or hold within their own holon
(the sum of an order's asks never exceeds the automatic division inside it). Every loss has one ceiling.
Fixtures follow the peer probes: an order's standing result equals its asks.

Checked after each settlement:
  replay    replaying the admissible orders reproduces the awards and the orders applied
  single    every applied order: prior loss + its full physical cost < its ceiling
  group     every loss: prior loss + the sum of counted debits of the orders applied on it < its ceiling
  conserve  with one loss in play and no unconfirmed claimant gaining, counted debits equal supply kept back
  protect   no order on a loss physically holds a claimant at or beyond its protection for that loss
  transfer  every transfer moves at most the donor's cut and stays within the order's holon
  rename    relabelling holons and claimants, and reversing every insertion order, changes nothing
"""
from collections import Counter
from fractions import Fraction as F
import random
import sys
from types import SimpleNamespace

from stage_f.coupling import preservation_fill
from stage_f.orders import Orders, Standing

Q = F(1, 4)


def build(rng):
    """A random tree: commons holons with child holons, claimants in leaf holons."""
    holons, parent = ["root"], {"root": None}
    for i in range(rng.randint(1, 4)):
        p = rng.choice(holons)
        if p.count("/") < 2:
            h = f"{p}/h{i}"
            holons.append(h)
            parent[h] = p
    leaves = [h for h in holons if not any(parent.get(c) == h for c in holons)]
    claimants = []
    for h in holons:
        if h in leaves or rng.random() < 0.3:
            for j in range(rng.randint(1, 2)):
                claimants.append((h, f"e{len(claimants)}"))
    if len(claimants) < 2:
        claimants.append(("root", "e_extra"))
    anc = {}
    for h in holons:
        chain, x = [], h
        while x is not None:
            chain.append(x)
            x = parent[x]
        anc[h] = tuple(chain)
    inside = {h: [k for k in claimants if h in anc[k[0]]] for h in holons}
    auto = {k: Q * rng.randint(0, 6) for k in claimants}
    if not any(auto.values()):
        auto[claimants[0]] = F(1)
    unconfirmed = {k for k in claimants if rng.random() < 0.15}
    losses = rng.choice([["L"], ["L"], ["L", "M"]])
    ceiling = {L: Q * rng.randint(1, 8) for L in losses}
    used = {L: rng.choice([F(0), F(0), Q]) for L in losses}
    proposals = {}
    for h in holons:
        if rng.random() < 0.55 and len(inside[h]) >= 1:
            mine = inside[h]
            asks = dict((k, auto[k]) for k in mine)
            for _ in range(rng.randint(1, 3)):              # move or hold quarter units inside the holon
                donor = rng.choice(mine)
                if asks[donor] < Q:
                    continue
                asks[donor] -= Q
                if rng.random() < 0.6 and len(mine) > 1:
                    asks[rng.choice([k for k in mine if k != donor])] += Q
            if asks != {k: auto[k] for k in mine}:
                proposals[h] = (asks, rng.choice(losses))
    return SimpleNamespace(anc=anc, inside=inside, auto=auto, unconfirmed=unconfirmed, ceiling=ceiling,
                           used=used, proposals=proposals, losses=losses, claimants=claimants)


def solve(c, reverse=False):
    flip = (lambda d: dict(reversed(list(d.items())))) if reverse else (lambda d: dict(d))
    supply = sum(c.auto.values())

    def divide(asks, spent, kept):
        room = supply - sum(spent.values()) - sum(kept.values())
        return preservation_fill(asks, (), [(list(asks), room)], {})

    inside = {h: (list(reversed(ks)) if reverse else list(ks)) for h, ks in c.inside.items() if
              any(h == k[0] or h in c.anc[k[0]] for k in c.claimants)}
    need = {k: F(2) for k in c.auto}
    ceilings = {h: c.ceiling[loss] for h, (_, loss) in c.proposals.items()}
    solver = Orders(flip(c.anc), flip(inside), need, c.unconfirmed, flip(c.auto), divide, dict(c.used),
                    flip(ceilings), lambda *_: F(2))
    orders = {h: Standing(SimpleNamespace(order_id=h, exception=True, loss_id=loss), flip(asks), flip(asks))
              for h, (asks, loss) in flip(c.proposals).items()}
    return solver, solver.settle(orders, {})


def relabel(c, rng):
    names = {h: f"x{rng.randrange(10**6)}_{i}" for i, h in enumerate(c.anc)}
    names["root"] = "root"
    ek = lambda k: (names[k[0]], "c" + k[1][::-1])
    return SimpleNamespace(
        anc={names[h]: tuple(names[a] for a in chain) for h, chain in c.anc.items()},
        inside={names[h]: [ek(k) for k in ks] for h, ks in c.inside.items()},
        auto={ek(k): v for k, v in c.auto.items()}, unconfirmed={ek(k) for k in c.unconfirmed},
        ceiling=dict(c.ceiling), used=dict(c.used), losses=c.losses, claimants=[ek(k) for k in c.claimants],
        proposals={names[h]: ({ek(k): v for k, v in asks.items()}, loss) for h, (asks, loss) in c.proposals.items()},
    ), names, ek


def check(c, rng):
    problems, seen = [], Counter()
    try:
        s, r = solve(c)
    except Exception as e:
        return [f"crash {type(e).__name__}: {e}"], seen
    applied = set(r.applied)
    seen["orders"] += len(c.proposals)
    seen["applied"] += len(applied)
    seen["refused"] += len(set(c.proposals) - applied)
    seen["transfers"] += len(r.transfers)
    seen["protections"] += len(s.protections)
    again = s.replay(set(s.admissible))
    if again.paid != r.paid or set(again.applied) != applied:
        problems.append("replay")
    for n in applied:
        use = r.uses.get(n)
        if use is None:
            continue
        if not c.used[use.loss] + use.cost < c.ceiling[use.loss]:
            problems.append(f"single {n}: {c.used[use.loss]} + {use.cost} >= {c.ceiling[use.loss]}")
    for L in c.losses:
        counted = sum((r.uses[n].counted for n in applied if n in r.uses and r.uses[n].loss == L), F(0))
        if counted and not c.used[L] + counted < c.ceiling[L]:
            problems.append(f"group {L}: {c.used[L]} + {counted} >= {c.ceiling[L]}")
    kept = sum(c.auto.values()) - sum(r.paid.values())
    in_play = {r.uses[n].loss for n in applied if n in r.uses}
    # Verified displacement also counts against a loss (a verified claimant cut for an unconfirmed one), so
    # conservation is checked only where no unconfirmed claimant gained.
    gained_unconfirmed = any(r.paid[k] > c.auto[k] for k in c.unconfirmed)
    if len(in_play) <= 1 and not gained_unconfirmed:
        counted = sum((r.uses[n].counted for n in applied if n in r.uses), F(0))
        if counted != kept:
            problems.append(f"conserve: counted {counted} != kept back {kept}")
        seen["conservation checked"] += 1
    moved = Counter()
    for t in r.transfers:
        moved[t.donor] += t.amount
        if t.jurisdiction not in c.anc[t.donor[0]] or t.jurisdiction not in c.anc[t.recipient[0]]:
            problems.append(f"transfer outside its holon {t}")
    for k, out in moved.items():
        if out > c.auto[k] - r.paid[k]:
            problems.append(f"transfer exceeds cut for {k}")
    for (L, k), p in s.protections.items():
        # A protection binds orders citing the same loss. Nested orders on one loss overlap, so take the most
        # any one of them physically holds from k.
        held = max([dict(r.uses[n].affected).get(k, F(0)) for n in applied if n in r.uses and r.uses[n].loss == L]
                   + [F(0)])
        if held > 0 and not c.used[L] + held < p:
            problems.append(f"protect {L},{k}: an order on {L} holds {held} with protection {p}")
    # rename and reverse
    try:
        c2, names, ek = relabel(c, rng)
        s2, r2 = solve(c2, reverse=True)
        if {ek(k): v for k, v in r.paid.items()} != dict(r2.paid) or {names[n] for n in applied} != set(r2.applied):
            problems.append("rename")
    except Exception as e:
        problems.append(f"rename crash {type(e).__name__}: {e}")
    return problems, seen


def main():
    cases = int(sys.argv[1]) if len(sys.argv) > 1 else 3000
    rng = random.Random(int(sys.argv[2]) if len(sys.argv) > 2 else 2412)
    bad, total, kinds = 0, Counter(), Counter()
    example = {}
    for i in range(cases):
        c = build(rng)
        problems, seen = check(c, rng)
        total += seen
        if problems:
            bad += 1
            for p in problems:
                kinds[p.split()[0]] += 1
                example.setdefault(p.split()[0], (i, p, c))
    print(f"{cases} random settlements, {bad} with a violated property; {dict(total)}")
    for k, n in kinds.items():
        i, p, c = example[k]
        print(f"  {k}: {n} cases. First: case {i}: {p}")
        print(f"     auto={ {f'{h}:{e}': str(v) for (h, e), v in c.auto.items()} } ceiling={ {L: str(v) for L, v in c.ceiling.items()} } "
              f"used={ {L: str(v) for L, v in c.used.items()} } unconfirmed={sorted(c.unconfirmed)}")
        for h, (asks, loss) in c.proposals.items():
            print(f"     order at {h} on {loss}: { {f'{kh}:{e}': str(v) for (kh, e), v in asks.items()} }")
    return bad


if __name__ == "__main__":
    sys.exit(bool(main()))
