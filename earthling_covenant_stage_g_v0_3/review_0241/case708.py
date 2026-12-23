import random, sys
from fractions import Fraction as F
from types import SimpleNamespace
sys.path.append(sys.argv[1])
import solver_properties as gen
from stage_f.coupling import preservation_fill
from stage_f.orders import Orders, Standing
Q = F(1, 4)
rng = random.Random(2412)
for i in range(709):
    c = gen.build(rng)
    if not c.proposals:
        continue
    ceilings = {h: max(Q, c.ceiling[loss] + Q * rng.choice([-2, -1, 0, 0, 1, 2])) for h, (_, loss) in c.proposals.items()}
    if i < 708:
        continue
    print("anc", c.anc); print("auto", {k: str(v) for k, v in c.auto.items()}, "unconfirmed", c.unconfirmed)
    print("used", {k: str(v) for k, v in c.used.items()}, "ceilings", {k: str(v) for k, v in ceilings.items()})
    for h, (a, L) in c.proposals.items(): print(" order", h, L, {k: str(v) for k, v in a.items()})
    supply = sum(c.auto.values())
    divide = lambda asks, spent, kept: preservation_fill(asks, (), [(list(asks), supply - sum(spent.values()) - sum(kept.values()))], {})
    s = Orders(c.anc, c.inside, {k: F(2) for k in c.auto}, c.unconfirmed, c.auto, divide, dict(c.used), ceilings, lambda *_: F(2))
    r = s.settle({h: Standing(SimpleNamespace(order_id=h, exception=True, loss_id=L), a, a) for h, (a, L) in c.proposals.items()}, {})
    print("admissible", sorted(s.admissible), "solo", getattr(s, '_solo_debit', '-'), "prot", s.protections)
    print("applied", sorted(r.applied))
    for n, w in r.aside.items(): print("  aside", n, w)
    for n, u in r.uses.items(): print("  use", n, u.loss, "cost", u.cost, "counted", u.counted, "affected", u.affected, "displaced", u.displaced)
    print("paid", {k: str(v) for k, v in r.paid.items() if v != c.auto[k]})
    full = s.replay(set(s.admissible))
    print("first joint pass uses (replay all admissible):", {n: (str(u.cost), str(u.counted)) for n, u in full.uses.items()})
