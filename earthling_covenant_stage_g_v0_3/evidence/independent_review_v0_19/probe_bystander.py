"""Amendment 5 §1: is a panel barred from reviewing a cut its decision did not contribute to?

A, B and C share a root. The root's ordinary order names only A and B, at exactly what they would receive anyway, so
it changes nobody's preservation. C's own exception cuts c. With or without the root's order, c receives the same.
Amendment 5 §1 bars participants in decisions that contribute to the reduction. The root's panel took part in no
such decision, so it should be able to review C's case. The run also checks that C's payment is the same with and
without the root's order.

Usage: PYTHONPATH=<release> python3 -B probe_bystander.py
"""
from fractions import Fraction as F

from stage_b.verification import PanelVote
from stage_f.coupling import ContinuityException
from stage_f.holon import SHORTAGES, CaseKind
from tests.stage_f_fixtures import APPEAL_VOTES, PANEL, REVIEW_PANEL, REVIEW_VOTES, VOTES, backed, commons, family, got, person, with_shock

ROOT_PANEL = tuple(PanelVote(n, True) for n in ("X1", "X2"))
ROSTER = PANEL | REVIEW_PANEL | {"X1", "X2"}


def run(with_parent):
    people = {n: (person(n.lower(), 3, 0, 0),) for n in "ABC"}
    t, x = family(commons(22), people, {n: commons(21) for n in "ABC"})

    def play(rnd):
        data = with_shock(x, "root", 2 - 20 * F(3, 16))
        for n in "ABC":
            data = with_shock(data, n, 1 - 20 * F(3, 16))
        return t.run_round(rnd, data)

    first = play(1)
    auto = dict(zip("ABC", got(first, "A", "B", "C")))
    case = {n: next(c.case_id for c in first.nodes[n].open_cases if c.kind in SHORTAGES) for n in ("C", "root")}
    e = ContinuityException(F(5), "protect", "doc", "lab", True, True, APPEAL_VOTES, PANEL, loss_id="L")
    t.issue_panel_order("cut-C", case["C"], {("C", "c"): auto["C"] - F(1, 6)}, "continuity", VOTES, PANEL, 2, 2,
                        backed(t, e, "C"))
    if with_parent:
        t.issue_panel_order("parent", case["root"], {("A", "a"): auto["A"], ("B", "b"): auto["B"]}, "confirm A and B",
                            ROOT_PANEL, ROSTER, 2, 2)
    second = play(2)
    withheld = next(c for c, _ in t.review_queue() if c.kind is CaseKind.WITHHELD and c.node_id == "C")
    try:
        t.complete_review(withheld.case_id, "review by the root's panel", ROOT_PANEL, ROSTER)
        root_panel = "allowed"
    except PermissionError as err:
        root_panel = f"refused ({err})"
    return dict(auto=auto, round2=dict(zip("ABC", got(second, "A", "B", "C"))),
                applied={n: second.nodes[n].panel_order_applied for n in ("C", "root")}, root_panel_reviews_C=root_panel)


if __name__ == "__main__":
    for with_parent in (False, True):
        out = run(with_parent)
        print("root order:", "yes" if with_parent else "no ")
        for k, v in out.items():
            print("   ", k, {a: str(b) for a, b in v.items()} if isinstance(v, dict) else v)
