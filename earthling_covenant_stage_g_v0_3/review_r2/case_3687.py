"""Case 3687 of the solver_properties.py stream (seed 2412): what extending the exemption to the per-order
check trades away. Run from a Stage F root: PYTHONPATH=. python3 -B case_3687.py

Loss L: ceiling 3/4, 1/4 already used. Orders (all on L):
  root       moves 1/4 from e2 and 1/4 from e3 up to e0 and e1; holds nothing alone
  h0         holds e2 by 1/4
  h0/h1      holds e2 by 1/4
  h0/h2      holds e3 by 1/2 and e4 by 1/4 (refused alone: 1/4 + 3/4 reaches the ceiling)
r2 as written: the root order is refused by the per-order check; h0 and h0/h1 apply.
Exemption extended to the per-order check: the root order is spared, the group check refers h0 and h0/h1,
and the root order applies alone. With the root order in force the loss reaches the ceiling; without it,
the two holds fit.
"""
from fractions import Fraction as F
from types import SimpleNamespace
from stage_f.coupling import preservation_fill
from stage_f.orders import Orders, Standing

anc = {"root": ("root",), "h0": ("h0", "root"), "h0/h1": ("h0/h1", "h0", "root"), "h0/h2": ("h0/h2", "h0", "root")}
e0, e1, e2, e3, e4 = ("root", "e0"), ("root", "e1"), ("h0/h1", "e2"), ("h0/h2", "e3"), ("h0/h2", "e4")
auto = {e0: F(5, 4), e1: F(0), e2: F(1, 4), e3: F(5, 4), e4: F(3, 4)}
proposals = {"root": {e0: F(3, 2), e1: F(1, 4), e2: F(0), e3: F(1), e4: F(3, 4)},
             "h0": {e2: F(0), e3: F(5, 4), e4: F(3, 4)}, "h0/h1": {e2: F(0)}, "h0/h2": {e3: F(3, 4), e4: F(1, 2)}}
inside = {h: [k for k in auto if h in anc[k[0]]] for h in anc}
supply = sum(auto.values())
divide = lambda asks, spent, kept: preservation_fill(asks, (), [(list(asks), supply - sum(spent.values()) - sum(kept.values()))], {})
s = Orders(anc, inside, dict.fromkeys(auto, F(2)), (), auto, divide, {"L": F(1, 4)}, dict.fromkeys(proposals, F(3, 4)), lambda *_: F(2))
r = s.settle({h: Standing(SimpleNamespace(order_id=h, exception=True, loss_id="L"), a, a) for h, a in proposals.items()}, {})
print("admissible alone:", sorted(s.admissible), "| applied together:", sorted(r.applied))
for h, why in sorted(r.aside.items()): print("   ", why[:110])
print("supply kept back:", supply - sum(r.paid.values()))
