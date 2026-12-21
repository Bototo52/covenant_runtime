"""Amendment 5 §2 with an exception order above the ordinary parent.

root (supplies 2) -> mid (3/2) -> A (1), B (1); root -> C (1). Every claimant needs 2 and normally receives 2/3.
- A's exception keeps a at 1/2 against loss L.
- mid's ordinary order gives a 1/2 and b 5/6: on its own it moves 1/6 from a to b, the same cut as A's exception.
- Optionally, the root's exception keeps c at 1/2 against a different loss M and leaves a and b as mid decides.

Amendment 5 §2 says the reduction mid's order would produce on its own is mid's reallocation, so A's exception
records nothing kept back and L is not charged. The root's exception concerns only c and a different loss, so adding
it should not change how a's cut is accounted.

Usage: PYTHONPATH=<release> python3 -B probe_option_a_above.py
"""
from fractions import Fraction as F

from stage_b.verification import PanelVote
from stage_f.coupling import ContinuityException
from stage_f.holon import SHORTAGES
from tests.stage_f_fixtures import (APPEAL_VOTES, FRESH_VOTES, PANEL, REVIEW_PANEL, VOTES, Holon, HolonTree, NodeRoundInput,
                                    backed, commons, got, person, recognize, with_shock)

MID_PANEL = tuple(PanelVote(n, True) for n in ("X1", "X2"))
ROSTER = PANEL | REVIEW_PANEL | {"X1", "X2"}
STOCK = {"A": F(21), "B": F(21), "C": F(21), "mid": F(43, 2), "root": F(22)}


def tree():
    mid = Holon("mid", (Holon("A", commons=commons(STOCK["A"])), Holon("B", commons=commons(STOCK["B"]))), commons(STOCK["mid"]))
    t = HolonTree(Holon("root", (mid, Holon("C", commons=commons(STOCK["C"]))), commons(STOCK["root"])))
    x = {n: NodeRoundInput((person(n.lower(), 2, 0, 0),)) for n in "ABC"}
    recognize(t, x)
    return t, x


def run(child, parent, above):
    t0, x0 = tree()
    closing = t0.run_round(1, x0)
    t, x = tree()
    data = dict(x)
    for n, s in STOCK.items():                                 # round 2 opens at the same stocks as round 1
        data = with_shock(data, n, s - closing.nodes[n].flow.step.closing_stock)
    first = t.run_round(1, data)
    case = {n: next(c.case_id for c in first.nodes[n].open_cases if c.kind in SHORTAGES) for n in ("A", "mid", "root")}
    if child:
        e = ContinuityException(F(5), "protect a", "doc", "lab", True, True, APPEAL_VOTES, PANEL, loss_id="L")
        t.issue_panel_order("hold-a", case["A"], {("A", "a"): F(1, 2)}, "continuity", VOTES, PANEL, 2, 2, backed(t, e, "A"))
    if parent:
        t.issue_panel_order("mid-moves", case["mid"], {("A", "a"): F(1, 2), ("B", "b"): F(5, 6)}, "reallocation",
                            MID_PANEL, ROSTER, 2, 2)
    if above:
        e = ContinuityException(F(5), "protect c", "doc2", "lab", True, True, APPEAL_VOTES, PANEL, loss_id="M")
        t.issue_panel_order("root-holds-c", case["root"], {("A", "a"): F(2, 3), ("B", "b"): F(5, 6), ("C", "c"): F(1, 2)},
                            "continuity", FRESH_VOTES, PANEL, 2, 2, backed(t, e, "root"))
    rep = t.run_round(2, x)
    return dict(got=tuple(str(v) for v in got(rep, "A", "B", "C")),
                applied=tuple(n for n in ("A", "mid", "root") if rep.nodes[n].panel_order_applied),
                extraction={n: str(rep.nodes[n].flow.step.extraction) for n in ("mid", "root")},
                kept_back_A=str(rep.nodes["A"].kept_back), loss_L=str(t.loss_usage("L") if child else 0),
                realloc_A=rep.nodes["A"].reallocation_cuts, problems=t.problems(t.checkpoint()))


if __name__ == "__main__":
    for label, args in (("A's exception alone", (True, False, False)), ("mid's order alone", (False, True, False)),
                        ("A's exception + mid's order", (True, True, False)),
                        ("A's exception + mid's order + root's exception on c", (True, True, True)),
                        ("mid's order + root's exception on c", (False, True, True))):
        out = run(*args)
        print(label)
        for k, v in out.items():
            print("   ", k, v)
