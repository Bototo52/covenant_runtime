"""Independent reviewer cases for Stage F v0.24 -> v0.24.1 group referral.

Run with PYTHONPATH=<tree root>. Prints one block per case.
"""
import sys
from fractions import Fraction as F
from types import SimpleNamespace

from stage_f.coupling import preservation_fill
from stage_f.orders import Orders, Standing

H = F(1, 2)


def build(paths, inside, auto, need, total, prior, ceilings, unconfirmed=(), stated=None):
    stated = stated or {}

    def divide(asks, spent, kept):
        room = total - sum(spent.values(), F(0)) - sum(kept.values(), F(0))
        return preservation_fill(asks, (), [(list(asks), max(F(0), room))], stated)

    return Orders(paths, inside, need, set(unconfirmed), auto, divide, prior, ceilings, lambda *_: F(5))


def order(oid, loss, asks, exception=True):
    return Standing(SimpleNamespace(order_id=oid, exception=exception if loss else None, loss_id=loss),
                    dict(asks), dict(asks))


def show(name, solver, d, auto):
    print(f"== {name}")
    print("  admissible:", sorted(solver.admissible))
    print("  applied   :", dict(sorted(d.applied.items())))
    for n, why in sorted(d.aside.items()):
        print(f"  aside {n:5s}: {why}")
    print("  counted   :", {n: str(u.counted) for n, u in sorted(d.uses.items())},
          " cost:", {n: str(u.cost) for n, u in sorted(d.uses.items())})
    loss_use = {}
    for u in d.uses.values():
        loss_use[u.loss] = loss_use.get(u.loss, F(0)) + u.counted
    print("  loss use  :", {k: str(v) for k, v in sorted(loss_use.items())})
    print("  paid!=auto:", {f"{k[0]}.{k[1]}": str(v) for k, v in sorted(d.paid.items()) if v != auto[k]})
    print("  solo_debit:", {f"{n}/{l}": str(v) for (n, l), v in sorted(getattr(solver, '_solo_debit', {}).items())})


# Structure S1: x contains c (a1, a2); y contains b.
P1 = {'root': ('root',), 'x': ('x', 'root'), 'c': ('c', 'x', 'root'), 'y': ('y', 'root')}
a1, a2, b = ('c', 'a1'), ('c', 'a2'), ('y', 'b')
IN1 = {'root': [a1, a2, b], 'x': [a1, a2], 'c': [a1, a2], 'y': [b]}
AUTO1 = {a1: F(1), a2: F(1), b: F(1)}
NEED1 = {a1: F(1), a2: F(3, 2), b: F(1)}


def s1(prior, ceil, A, P, S, p_loss='L', unconfirmed=(), stated=None):
    solver = build(P1, IN1, AUTO1, NEED1, F(3), prior, ceil, unconfirmed, stated)
    st = {}
    if A is not None:
        st['c'] = order('A', 'L', A)
    if P is not None:
        st['x'] = order('P1', p_loss, P)
    if S is not None:
        st['y'] = order('S', 'L', S)
    return solver, solver.settle(st, {})


REALLOC = {a1: H, a2: F(3, 2)}          # A alone: moves 1/2 from a1 to a2, withholds nothing
HOLD_A = {a1: H, a2: F(1)}              # A alone withholds 1/2 of a1
P_HOLD = {a1: H, a2: F(1)}              # P1 withholds 1/2 of a1
S_HOLD = {b: H}


def c1():
    s, d = s1({}, {'A': F(1), 'P1': F(1), 'S': F(1)}, REALLOC, P_HOLD, S_HOLD)
    show("C1 spared order (A realloc under P1 duplicate hold; S sibling); ceilings 1, prior 0", s, d, AUTO1)
    for sub in (('c', 'x', 'y'), ('x', 'y'), ('c', 'y'), ('c',), ('c', 'x')):
        r = s.replay(sub)
        print(f"  replay{sub}: applied={sorted(r.applied)} aside={sorted(r.aside)}")


def c2():
    s, d = s1({}, {'A': F(1), 'P1': F(1), 'S': F(1)}, HOLD_A, P_HOLD, S_HOLD)
    show("C2 duplicate hold at two tiers (A and P1 both withhold a1 1/2)", s, d, AUTO1)


def c3():
    s, d = s1({}, {'A': F(1), 'S': F(1)}, REALLOC, None, S_HOLD, unconfirmed={a2}, stated={a2: F(3, 2)})
    show("C3 verified displacement (A moves verified a1 to unconfirmed a2) + S sibling", s, d, AUTO1)


# Structure S2: x contains c (a1,a2); y contains c2 (e1,e2); z contains d.
P2 = {'root': ('root',), 'x': ('x', 'root'), 'c': ('c', 'x', 'root'),
      'y': ('y', 'root'), 'c2': ('c2', 'y', 'root'), 'z': ('z', 'root'), 'w': ('w', 'root')}
e1, e2, dd, ww = ('c2', 'e1'), ('c2', 'e2'), ('z', 'd'), ('w', 'w')
IN2 = {'root': [a1, a2, e1, e2, dd, ww], 'x': [a1, a2], 'c': [a1, a2], 'y': [e1, e2], 'c2': [e1, e2],
       'z': [dd], 'w': [ww]}
AUTO2 = {k: F(1) for k in IN2['root']}
NEED2 = {**AUTO2, a2: F(3, 2), e2: F(3, 2)}


def s2(prior, ceil, orders):
    solver = build(P2, IN2, AUTO2, NEED2, F(6), prior, ceil)
    return solver, solver.settle(orders, {})


def c4():
    s, d = s2({}, {'P1': F(2), 'Q1': F(2), 'A': F(1), 'A2': F(1)},
              {'x': order('P1', 'L1', P_HOLD), 'c': order('A', 'L2', REALLOC),
               'y': order('Q1', 'L1', {e1: H, e2: F(1)}), 'c2': order('A2', 'L2', {e1: H, e2: F(3, 2)})})
    show("C4 two losses: L2 group = two solo-zero orders charged under L1 holds (fallback, pass 1)", s, d, AUTO2)


def c5():
    s, d = s1({}, {'A': F(3, 4), 'P1': F(2), 'S': F(2)}, REALLOC, P_HOLD, S_HOLD, p_loss='L1')
    show("C5 split: spared A (ceiling 3/4) vs active S (ceiling 2), separate branches; P1 on L1", s, d, AUTO1)


def c6():
    s, d = s1({'L': F(1, 4)}, {'A': F(1), 'P1': F(1), 'S': F(1)}, REALLOC, P_HOLD, S_HOLD)
    show("C6 prior usage 1/4 near ceiling 1 (S1 spared structure)", s, d, AUTO1)
    s, d = s1({'L': F(1, 4)}, {'A': F(1), 'P1': F(1), 'S': F(1)}, REALLOC, P_HOLD, {b: F(7, 8)})
    show("C6b prior 1/4, S cut 1/8: together 5/8 -> 7/8 < 1, nobody over", s, d, AUTO1)


def c7():
    s, d = s1({'L': H}, {'A': F(1), 'P1': F(2), 'S': F(1)}, REALLOC, P_HOLD, {b: F(7, 8)}, p_loss='L1')
    show("C7 spared A pushed over its own ceiling by joint charge (prior 1/2; P1 on L1) -> per-order check", s, d, AUTO1)


def c8():
    s, d = s2({}, {'P1': F(2), 'Q1': F(2), 'A': F(1), 'A2': F(1), 'S': F(1)},
              {'x': order('P1', 'L1', P_HOLD), 'c': order('A', 'L', REALLOC),
               'y': order('Q1', 'L1', {e1: H, e2: F(1)}), 'c2': order('A2', 'L', {e1: H, e2: F(3, 2)}),
               'z': order('S', 'L', {dd: H})})
    show("C8 S active + two spared on L: S referred, then spared pair over on re-settle (fallback, pass 2)", s, d, AUTO2)


# Structure S3: like S1 but a1 lives in g inside c, with a solo-refused order R at g.
P3 = {'root': ('root',), 'x': ('x', 'root'), 'c': ('c', 'x', 'root'), 'g': ('g', 'c', 'x', 'root'),
      'y': ('y', 'root')}
g1 = ('g', 'a1')
IN3 = {'root': [g1, a2, b], 'x': [g1, a2], 'c': [g1, a2], 'g': [g1], 'y': [b]}
AUTO3 = {g1: F(1), a2: F(1), b: F(1)}
NEED3 = {g1: F(1), a2: F(3, 2), b: F(1)}


def c9():
    solver = build(P3, IN3, AUTO3, NEED3, F(3), {}, {'R': F(3, 4), 'A': F(1), 'P1': F(2), 'S': F(1)})
    d = solver.settle({'g': order('R', 'L', {g1: F(1, 4)}), 'c': order('A', 'L', {g1: H, a2: F(3, 2)}),
                       'x': order('P1', 'L1', {g1: H, a2: F(1)}), 'y': order('S', 'L', {b: F(3, 4)})}, {})
    show("C9 retained protection (L, a1)=3/4 lowers spared A's limit; A,S ceilings equal (no split)", solver, d, AUTO3)
    print("  protections:", {f"{l}/{k[1]}": str(v) for (l, k), v in solver.protections.items()})


def c10():
    s, d = s2({}, {'P1': F(2), 'Q1': F(2), 'A': F(1), 'A2': F(1), 'S': F(1), 'T': F(2)},
              {'x': order('P1', 'L1', P_HOLD), 'c': order('A', 'L', REALLOC),
               'y': order('Q1', 'L1', {e1: H, e2: F(1)}), 'c2': order('A2', 'L', {e1: H, e2: F(3, 2)}),
               'z': order('S', 'L', {dd: F(7, 8)}), 'w': order('T', 'L', {ww: F(7, 8)})})
    show("C10 actives S (ceil 1) and T (ceil 2) split; remainder only spared A, A2 (second fallback)", s, d, AUTO2)


CASES = dict(c1=c1, c2=c2, c3=c3, c4=c4, c5=c5, c6=c6, c7=c7, c8=c8, c9=c9, c10=c10)



def c4b():
    s, d = s2({}, {'P1': F(2), 'Q1': F(2), 'A': F(3, 2), 'A2': F(2)},
              {'x': order('P1', 'L1', P_HOLD), 'c': order('A', 'L2', REALLOC),
               'y': order('Q1', 'L1', {e1: H, e2: F(1)}), 'c2': order('A2', 'L2', {e1: H, e2: F(3, 2)})})
    show("C4b all-spared L2 group whose members disagree on ceiling (3/2 vs 2), under ceiling", s, d, AUTO2)


CASES['c4b'] = c4b


if __name__ == '__main__':
    for name in (sys.argv[1:] or CASES):
        try:
            CASES[name]()
        except Exception as exc:  # report, keep going
            print(f"== {name}: EXCEPTION {type(exc).__name__}: {exc}")
