"""Scenes for the causal-independence checks (Gate v1.3, Amendment 5 section 5).

Every claimant needs 2 and the automatic division gives each the same share: 2/3 in the nested scene, 54/95
in the sibling scene. Orders move a quarter of that share (1/6 in the nested scene). They are filed after
round 1 and act from round 2. Each order has its own panel, so a test can ask which panels may close which
review.

  nested   root -> mid -> A, B;  root -> C
  sibling  the same, with a further branch root -> side -> D, E
"""
from fractions import Fraction as F

from stage_b.verification import PanelVote
from stage_f.coupling import ContinuityException
from stage_f.holon import SHORTAGES, CaseKind
from tests.stage_f_fixtures import (APPEAL_VOTES, FRESH_VOTES, PANEL, REVIEW_PANEL, REVIEW_VOTES, VOTES, Holon,
                                    HolonTree, NodeRoundInput, backed, commons, got, person, recognize, with_shock)


def votes(*names):
    return tuple(PanelVote(n, True) for n in names)


PANELS = {                                       # order -> the panel that issued it
    "hold-a": VOTES,                             # P1, P2
    "mid-moves": votes("X1", "X2"),
    "root-holds-c": FRESH_VOTES,                 # P9, P10
    "side-moves": votes("Y1", "Y2"),
    "mid-holds-a": votes("Z1", "Z2"),
    "low-a": votes("V1", "V2"),
}
OUTSIDE = REVIEW_VOTES                           # R1, R2: no part in any order, approval or loss
ROSTER = PANEL | REVIEW_PANEL | {m.member_id for p in PANELS.values() for m in p}
CUTS = (CaseKind.WITHHELD, CaseKind.REALLOCATION_CUT)


def _tree(shape):
    leaf = lambda n: Holon(n, commons=commons(21))
    mid = Holon("mid", (leaf("A"), leaf("B")), commons(F(43, 2)))
    stock = {n: F(21) for n in "ABC"} | {"mid": F(43, 2)}
    people = "ABC"
    if shape == "nested":
        top = Holon("root", (mid, leaf("C")), commons(22))
        stock["root"] = F(22)
    elif shape == "sibling":
        side = Holon("side", (leaf("D"), leaf("E")), commons(F(43, 2)))
        top = Holon("root", (mid, leaf("C"), side), commons(20 + F(10, 3)))
        stock |= {"D": F(21), "E": F(21), "side": F(43, 2), "root": 20 + F(10, 3)}
        people = "ABCDE"
    else:
        raise ValueError(shape)
    t = HolonTree(top)
    x = {n: NodeRoundInput((person(n.lower(), 2, 0, 0),)) for n in people}
    recognize(t, x)
    return t, x, stock, people


class Scene:
    """One tree, with the chosen orders in force from round 2 to `last`, run for `rounds` rounds.

    Every round opens at the same stocks. A twin scene runs each round first to learn where the stocks would
    close, and the real round carries the shock that puts them back. A shock acts after a round is paid, so
    it changes nothing in that round. `reviews` lists (after round, holon, case kind, panel) to complete.
    """

    def __init__(self, *orders, shape="nested", last=2, hold=None, rounds=2, reviews=()):
        self._made = dict(shape=shape, last=last, hold=hold)
        self.orders, self.reviews, self.reports = orders, tuple(reviews), {}
        t0, x0, stock, self.people = _tree(shape)
        self.stock = stock
        closing = t0.run_round(1, x0)
        self.tree, self.x, _, _ = _tree(shape)
        t = self.tree
        first = t.run_round(1, self._restoring(closing))
        shares = set(got(first, *self.people))
        assert len(shares) == 1, shares
        base = self.base = shares.pop()                  # the automatic share
        step = self.step = base / 4
        low, high = base - step, base + step
        hold = low if hold is None else hold
        top = "root"
        case = {n: next(c.case_id for c in first.nodes[n].open_cases if c.kind in SHORTAGES)
                for n in ("A", "mid", top, *(("side",) if shape == "sibling" else ()))}

        def exception(doc, loss):
            return ContinuityException(F(5), "protect " + loss, doc, "lab", True, True, APPEAL_VOTES, PANEL, loss_id=loss)

        issue = {
            "hold-a": lambda: t.issue_panel_order(
                "hold-a", case["A"], {("A", "a"): hold}, "continuity", PANELS["hold-a"], ROSTER, 2, last,
                backed(t, exception("doc", "L"), "A")),
            "low-a": lambda: t.issue_panel_order(                # ordinary, and alone it changes nothing
                "low-a", case["A"], {("A", "a"): low}, "priority", PANELS["low-a"], ROSTER, 2, last),
            "mid-moves": lambda: t.issue_panel_order(
                "mid-moves", case["mid"], {("A", "a"): low, ("B", "b"): high}, "reallocation",
                PANELS["mid-moves"], ROSTER, 2, last),
            "root-holds-c": lambda: t.issue_panel_order(
                "root-holds-c", case[top], {("A", "a"): base, ("B", "b"): high, ("C", "c"): low,
                                            **({("D", "d"): low, ("E", "e"): high} if shape == "sibling" else {})},
                "continuity", PANELS["root-holds-c"], ROSTER, 2, last, backed(t, exception("doc2", "M"), top)),
            "side-moves": lambda: t.issue_panel_order(
                "side-moves", case["side"], {("D", "d"): low, ("E", "e"): high}, "reallocation",
                PANELS["side-moves"], ROSTER, 2, last),
            "mid-holds-a": lambda: t.issue_panel_order(
                "mid-holds-a", case["mid"], {("A", "a"): hold, ("B", "b"): base}, "continuity",
                PANELS["mid-holds-a"], ROSTER, 2, last, backed(t, exception("doc", "L"), "mid")),
        }
        for name in orders:
            issue[name]()
        for r in range(2, rounds + 1):
            self.run(r)

    def _restoring(self, closing):
        data = dict(self.x)
        for n, s in self.stock.items():
            data = with_shock(data, n, s - closing.nodes[n].flow.step.closing_stock)
        return data

    def run(self, r):
        """Run round r, then complete the reviews listed for after it."""
        twin = Scene(*self.orders, rounds=r - 1, reviews=[v for v in self.reviews if v[0] < r], **self._made)
        self.report = self.reports[r] = self.tree.run_round(r, self._restoring(twin.tree.run_round(r, twin.x)))
        for after, node, kind, panel in self.reviews:
            if after == r:
                self.tree.complete_review(self.case(node, kind).case_id, "reviewed", panel, ROSTER)
        return self.report

    # -- what happened -----------------------------------------------------------------------------------

    def awards(self):
        return got(self.report, *self.people)

    def applied(self):
        return tuple(sorted(o for n in self.report.nodes.values() if (o := n.panel_order_applied)))

    def cases(self):
        return [c for c, _ in self.tree.review_queue() if c.kind in CUTS]

    def case(self, node, kind):
        return next(c for c in self.cases() if (c.node_id, c.kind) == (node, kind))

    def record(self, node, kind):
        """The three ledger fields for one deprivation under review."""
        return next(r for r in self.report.nodes[node].record.payload["causal_review"] if r["case"] == kind.value)

    def barred(self, node, kind, panel):
        """Whether `panel` is refused the review. Asked of a copy, so one answer cannot affect the next."""
        probe = Scene(*self.orders, rounds=max(self.reports), reviews=self.reviews, **self._made)
        try:
            probe.tree.complete_review(probe.case(node, kind).case_id, "probe", panel, ROSTER)
        except PermissionError:
            return True
        return False


scene = Scene
