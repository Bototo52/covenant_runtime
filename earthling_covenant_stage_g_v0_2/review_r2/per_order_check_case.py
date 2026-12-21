"""Can the per-order check (single_over) refuse an order that holds nothing alone? Run from a Stage F root."""
from fractions import Fraction as F
from types import SimpleNamespace
from stage_f.coupling import preservation_fill
from stage_f.orders import Orders, Standing

anc = {"root": ("root",), "h2": ("h2", "root"), "h2/h3": ("h2/h3", "h2", "root"), "h2/h4": ("h2/h4", "h2", "root")}
e1, e3, e4 = ("h2", "e1"), ("h2/h3", "e3"), ("h2/h4", "e4")
auto = {e1: F(1, 2), e3: F(1), e4: F(1)}
proposals = {
    "h2": {e1: F(3, 2), e3: F(1, 2), e4: F(1, 2)},     # moves 1/2 from e3 and 1/2 from e4 to e1; holds nothing
    "h2/h3": {e3: F(1, 2)},                            # holds e3 by 1/2
    "h2/h4": {e4: F(1, 2)},                            # holds e4 by 1/2
}
inside = {h: [k for k in auto if h in anc[k[0]]] for h in anc}
supply = sum(auto.values())
divide = lambda asks, spent, kept: preservation_fill(asks, (), [(list(asks), supply - sum(spent.values()) - sum(kept.values()))], {})
for ceiling in (F(3, 4), F(5, 4)):
    s = Orders(anc, inside, dict.fromkeys(auto, F(2)), (), auto, divide, {"L": F(0)}, dict.fromkeys(proposals, ceiling), lambda *_: F(2))
    r = s.settle({h: Standing(SimpleNamespace(order_id=h, exception=True, loss_id="L"), a, a) for h, a in proposals.items()}, {})
    print(f"ceiling {ceiling}: admissible {sorted(s.admissible)}; applied {sorted(r.applied)}")
    for h, why in r.aside.items(): print("   ", why)
    alone = s.replay({"h2"})
    print(f"   h2 alone: applied {sorted(alone.applied)}, debits { {n: str(u.cost) for n, u in alone.uses.items()} or 'none'}; "
          f"h2+h3: {sorted(s.replay({'h2', 'h2/h3'}).applied)} costs { {n: (str(u.cost), str(u.counted)) for n, u in s.replay({'h2', 'h2/h3'}).uses.items()} }")
