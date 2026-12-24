"""Random filings by people who keep changing roles, compared with a separate model of Amendments 1 to 3.

Panels, sources and sponsors are drawn from a small pool, so the same names keep turning up in different roles. The
model is written from the adopted text and shares no code with the engine. Every filing must be accepted or refused
as the model says, and every round must pay what the model says.

Half the trees have one commons that A and B share. It can give 1, they need 2 each, and orders are made for both.
In the other half A and B each have a commons of their own that can give 1 of 2, and orders are made for one of them,
possibly on the strength of the other's loss.
    PYTHONPATH=. python3 -B tests/random_roles.py 4000
"""
from __future__ import annotations

from collections import Counter
from dataclasses import replace
from fractions import Fraction as F
import random
import sys
from typing import List, Tuple

from stage_b.verification import PanelVote
from stage_e.capacity_controller import ControllerPolicy
from tests.stage_f_fixtures import NodeRoundInput, commons, family, got, person, with_shock
from tests.test_gate_v13_loss_register import exc

POOL = "CDEFGHIJKLMNOPQRSTUVWXYZ"
DUE = ControllerPolicy(F(0), F(0)).panel_deadline_rounds    # the kernel's review deadline, in rounds after the event
HELD = F(2, 5)
CUTS = {"root": ({"A": F(1, 2), "B": F(1, 10)}, {"A": F(1, 10), "B": F(1, 2)}, {"A": F(3, 10), "B": F(3, 10)}),
        "A": ({"A": F(3, 5)},), "B": ({"B": F(3, 5)},)}
SHIFT = {"A": F(9, 10), "B": F(1, 10)}                         # an order with no exception: nothing is held back


class Model:
    """Amendment 3, as adopted. A decision is a dict. `lost` is set once and never cleared."""

    def __init__(self, shared: bool) -> None:
        self.shared, self.round, self.used = shared, 1, F(0)
        self.loss, self.evidence, self.changes, self.approvals, self.orders = None, [], [], [], []
        self.stakes = {"A": set(), "B": set()}
        self.acts = {}                                         # (holon, kind of case, round) -> decisions behind it
        self.victims = {}                                      # (holon, kind of case, round) -> (order_holon, set of cut holons)
        self.covered = set()                                   # (holon, kind of case, round) an accepted review covered

    # -- who is independent of what

    def stake(self, holon: str) -> set:
        return set().union(*(self.stakes[h] for h in ("AB" if holon == "root" else holon)))

    def sources(self) -> set:
        return {e["source"] for e in self.evidence}

    def judges(self) -> set:
        """Everyone who registered the loss, took evidence for it or changed its ceiling."""
        return set().union(*(d["panel"] for d in (*([self.loss] if self.loss else ()), *self.evidence, *self.changes)))

    def independent(self, d) -> bool:
        of_loss = self.stake(self.loss["holon"]) if self.loss else set()
        panel = set(d["panel"])
        if d["kind"] == "terms":
            return not panel & (of_loss | self.sources())
        if d["kind"] == "evidence":
            return not panel & (of_loss | self.sources()) and d["source"] not in of_loss
        if d["kind"] == "approval":
            barred = self.stake(d["holon"]) | of_loss | self.judges()
            return not panel & (barred | self.sources()) and d["source"] not in barred
        barred = self.stake(d["holon"]) | (of_loss if d["tied"] else set())
        regs = set(self.loss["panel"]) if (d["tied"] and self.loss is not None) else set()
        return (not (panel | set(d["second"])) & (barred | (self.sources() if d["tied"] else set()) | regs)
                and d["source"] not in barred)

    def on_file(self) -> list:
        return [*([self.loss] if self.loss else ()), *self.evidence, *self.changes, *self.approvals, *self.orders]

    def holds(self, d) -> bool:
        """Independence is a continuing condition, and the end of a conflict does not restore it."""
        return not d["lost"] and self.independent(d)

    # -- what the loss permits

    def fold(self, rnd, own=frozenset()):
        x = self.loss
        ceiling, last, permits = x["ceiling"], x["last"], self.holds(x) and not own & set(x["panel"])
        for c in self.changes:
            if c["first"] > rnd:
                continue
            if self.holds(c) and not own & set(c["panel"]):
                ceiling, last, permits = c["ceiling"], c["last"], True
            else:                                              # it may still limit. It may not permit.
                ceiling, last = min(ceiling, c["ceiling"]), min(last, c["last"])
        return (ceiling, last) if permits and x["first"] <= rnd <= last else None

    def terms(self, rnd, own=frozenset()):
        vouched = any(self.holds(e) and not own & set(e["panel"]) for e in self.evidence)
        return self.fold(rnd, own) if vouched else None

    # -- filings: each returns whether it should be accepted, and records it if so

    def register(self, holon, ceiling, first, last, source, panel) -> bool:
        if source in self.stake(holon) | set(panel) or set(panel) & self.stake(holon):
            return False
        self.loss = dict(kind="terms", holon=holon, ceiling=ceiling, first=first, last=last, panel=panel, lost=False)
        self.evidence = [dict(kind="evidence", doc="d0", source=source, panel=panel, lost=False)]
        return True

    def attach(self, doc, source, panel) -> bool:
        stake = self.stake(self.loss["holon"])
        if source in stake | self.judges() | set(panel) or set(panel) & (stake | self.sources()):
            return False
        if not any((e["doc"], e["source"]) == (doc, source) and self.holds(e) for e in self.evidence):
            self.evidence.append(dict(kind="evidence", doc=doc, source=source, panel=panel, lost=False))
        return True

    def people(self, o) -> set:
        return {*o["panel"], *o["second"]}

    def amend(self, ceiling, first, last, panel) -> bool:
        approvers = {n for a in self.approvals for n in (*a["panel"], a["source"])}
        if last < first - 1 or set(panel) & (self.stake(self.loss["holon"]) | self.sources() | approvers):
            return False
        before = {r: self.fold(r) for r in range(1, 12)}
        self.changes.append(dict(kind="terms", ceiling=ceiling, first=first, last=last, panel=panel, lost=False))
        for o in self.orders:                                  # an order's own panels may not widen what it can use
            if o["tied"] and self.holds(o) and self.people(o) & set(panel):
                for r in range(o["first"], o["last"] + 1):
                    now = self.fold(r)
                    if now is not None and (before[r] is None or now[0] > before[r][0]):
                        self.changes.pop()
                        return False
        return True

    def approve(self, holon, most, first, last, source, panel) -> bool:
        d = dict(kind="approval", holon=holon, most=most, first=first, last=last, source=source, panel=panel, lost=False)
        if source in panel or not self.independent(d):
            return False
        self.approvals.append(d)
        return True

    def order(self, name, holon, terms, first, last, panel, excuse=None) -> bool:
        source, second, doc, ceiling = excuse or (None, (), None, None)
        d = dict(kind="order", name=name, holon=holon, terms=terms, first=first, last=last, panel=panel, second=second,
                 source=source, tied=excuse is not None and self.loss is not None, excused=excuse is not None, lost=False, staked={})
        if not self.independent(d) or source in {*panel, *second} or set(second) & set(panel):
            return False
        if d["tied"]:
            saved = list(self.evidence)
            if not self.attach(doc, source, second):
                return False
            own = frozenset(self.people(d))
            rounds = range(first, last + 1)
            if (any(self.terms(r, own) is None for r in rounds) or self.terms(first)[0] != ceiling
                    or self.terms(first, own)[0] != ceiling):
                self.evidence = saved
                return False
        self.orders.append(d)
        return True

    def withdraw(self, name, panel) -> bool:
        o = next(o for o in self.orders if o["name"] == name)
        if o["last"] <= self.round or set(panel) & self.stake(o["holon"]):
            return False
        o["withdrawn"], o["last"] = o["last"], self.round      # replaced orders stay replaced
        return True

    def hand_in(self, o) -> set:
        loss_stake = self.stake(self.loss["holon"]) if (o["tied"] and self.loss is not None) else set()
        return self.people(o) | {o["source"]} | self.stake(o["holon"]) | loss_stake

    def review(self, case, panel) -> bool:
        """Nobody closes the review of a decision they had a hand in, or gained or lost by."""
        barred = self.stake(case.node_id)
        cuts = {(case.node_id, case.kind.value, r) for r in range(case.opened_round, case.last_round + 1)} - self.covered
        for _, _, r in cuts:
            for d in self.acts.get((case.node_id, case.kind.value, r), ()):
                barred |= d.get("staked", {}).get(r, set())            # whoever had a stake when it was applied
                if d is self.loss:
                    barred |= self.stake(d["holon"]) | self.sources() | self.judges()
                else:
                    barred |= self.hand_in(d) if d["kind"] == "order" else {*d["panel"], d["source"]}
        if set(panel) & barred:
            return False
        self.covered |= cuts
        return True

    def victims_of(self, o) -> set:
        auto = F(1, 2) if self.shared else F(1)
        return {h for h, left in o["terms"].items() if left < auto}

    def overdue(self, o, rnd) -> bool:
        """Whether a cut this order made, or continues against the same claimant in the same shortage, is overdue."""
        my_victims = self.victims_of(o)
        for (node, kind, r), made in self.acts.items():
            if (node, kind, r) in self.covered or rnd <= r + (0 if kind == "reallocation_cut" else DUE):
                continue
            if any(d is o for d in made):
                return True
            src_holon, cut_set = self.victims.get((node, kind, r), (None, set()))
            if src_holon == o["holon"] and (cut_set & my_victims):
                return True
        return False

    # -- settlement

    def verdict(self, o, rnd):
        """Why an order waits, or None."""
        if not self.holds(o):
            return "order lapsed"
        if self.overdue(o, rnd):
            return "review overdue"
        if not o["excused"]:
            return None
        if not o["tied"]:
            return "unregistered"
        if self.terms(rnd, frozenset(self.people(o))) is None:
            return "loss not in force"
        for h, left in o["terms"].items():
            if h != o["holon"] and left < F(1, 2):
                a = next((a for a in reversed(self.approvals) if a["holon"] == h and a["first"] <= rnd), None)
                if (a is None or rnd > a["last"] or a["most"] < F(1, 2) - left or not self.holds(a)
                        or self.people(o) & {*a["panel"], a["source"]}):
                    return "not approved"
        return None

    def settle(self, stakes) -> Tuple[Tuple[F, F], List[str]]:
        self.round += 1
        rnd, self.stakes = self.round, stakes
        for d in self.on_file():
            d["lost"] = d["lost"] or not self.independent(d)
        paid = {h: F(1, 2) if self.shared else F(1) for h in "AB"}
        why, using = [], {}
        for node in ("root",) if self.shared else ("A", "B"):
            o = next((o for o in reversed(self.orders) if o["holon"] == node and o["first"] <= rnd), None)
            if o is None or rnd > o["last"]:
                why.append("withdrawn" if (o is not None and "withdrawn" in o) else "no order")
                continue
            reason = self.verdict(o, rnd)
            if reason:
                why.append(reason)
            elif o["excused"]:
                using[node] = (o, self.terms(rnd, frozenset(self.people(o)))[0])
            else:
                paid.update(o["terms"])
                o["staked"][rnd] = self.stake(node)
                self.acts["B", "reallocation_cut", rnd] = [o]
                self.victims["B", "reallocation_cut", rnd] = (node, self.victims_of(o))
                why.append("plain order")
        for n in [n for n, (_, ceiling) in using.items() if self.used + HELD >= ceiling]:
            del using[n]
            why.append("ceiling")
        if len(using) > 1:
            limits = {ceiling for _, ceiling in using.values()}
            if len(limits) > 1 or self.used + HELD * len(using) >= min(limits):
                for n in list(using):
                    del using[n]
                    why.append("ceiling")
        for node, (o, _) in using.items():
            paid.update(o["terms"])
            o["staked"][rnd] = self.stake(node) | self.stake(self.loss["holon"])
            self.used += HELD
            consent = [next(a for a in reversed(self.approvals) if a["holon"] == h and a["first"] <= rnd)
                       for h, left in o["terms"].items() if h != node and left < F(1, 2)]
            self.acts[node, "withheld", rnd] = [o, self.loss, *consent]
            self.victims[node, "withheld", rnd] = (node, self.victims_of(o))
            why.append("exception used" + ("" if len(using) == 1 else " by both"))
        return (paid["A"], paid["B"]), why


def votes(names):
    """A panel of people who all agree, sometimes with a dissenter, who has a seat like anyone else."""
    return tuple(PanelVote(n, i < 2) for i, n in enumerate(names))


def play(seed: int, rounds: int = 7) -> Tuple[List[str], Counter]:
    rng, shared, broken, seen = random.Random(seed), seed % 2 == 0, [], Counter()
    model = Model(shared)
    people, short = {n: (person(n.lower(), 2, 0, 0),) for n in "AB"}, ("root",) if shared else ("A", "B")
    tree, x = family(commons(21), people) if shared else family(commons(100), people, {n: commons(21) for n in "AB"})

    def steady(inputs, rnd):
        """Shocks that bring the tight stocks back to where they opened, so the shortage stays the same."""
        trial = tree._prepare(rnd, {n: inputs.get(n, NodeRoundInput()) for n in tree.topology.order}, "t", "t").report
        for n in short:
            s = trial.nodes[n].flow.step
            inputs = with_shock(inputs, n, s.opening_stock - s.post_extraction_stock - s.growth)
        return inputs

    first = tree.run_round(1, steady(x, 1))
    case = {n: first.nodes[n].open_cases[0].case_id for n in short}
    roster = frozenset(POOL)
    # Six groups who mostly keep to their own work: judging the loss, approving cuts, writing orders, reviewing
    # exceptions, supplying evidence and closing reviews. How often someone strays varies from tree to tree.
    shuffled, stray = rng.sample(POOL, len(POOL)), rng.choice((F(0), F(1, 20), F(1, 8), F(1, 3)))
    groups = [shuffled[i::6] for i in range(6)]

    def some(group, k=None):
        pool = list(POOL) if rng.random() < stray else groups[group]
        return tuple(rng.sample(pool, k or rng.choice((2, 2, 3))))

    def agree(what, expected, act):
        try:
            act()
            accepted = True
        except (PermissionError, ValueError):
            accepted = False
        seen[f"{what} {'accepted' if accepted else 'refused'}"] += 1
        if accepted != expected:
            broken.append(f"r{model.round}: {what} {'accepted' if accepted else 'refused'}, against the rules")

    for rnd in range(2, rounds + 1):
        for _ in range(rng.randint(2, 5) if rnd > 2 else 6):
            if broken:
                return broken, seen
            start = rnd + rng.choice((0, 0, 0, 1))
            last = rng.choice((start, 9, 9, 9))
            panel, source = some(0), some(4, 1)[0]
            if model.loss is None:
                if rng.random() < F(7, 8):
                    holon, cap = rng.choice(("A", "A", "B", "root")), F(rng.randint(2, 14), 5)
                    agree("registration", model.register(holon, cap, start, last, source, panel),
                          lambda: tree.register_loss("winter", cap, "units", "a loss", ("d0",), start, holon, source, True,
                                                     votes(panel), roster, last_round=last))
                    continue
                what = "order"
            else:
                what = rng.choice(("evidence", "amendment", "approval", "approval", "approval", "order", "order", "order",
                                   "withdrawal"))
            if what == "evidence":
                doc = rng.choice(("d0", "d1", "d2"))
                source = rng.choice((source, rng.choice(sorted(model.sources()))))
                agree(what, model.attach(doc, source, panel), lambda: tree.attach_loss_evidence(
                    "winter", doc, source, True, votes(panel), roster))
            elif what == "amendment":
                cap, last = F(rng.randint(1, 14), 5), rng.choice((9, 9, start, start - 1))
                panel = some(rng.choice((0, 0, 0, 2, 3)))      # an order's own panels try it too
                agree(what, model.amend(cap, start, last, panel), lambda: tree.amend_loss_ceiling(
                    "winter", cap, "new forecast", votes(panel), roster, start, last))
            elif what == "approval":
                holon, most, panel = rng.choice("AB"), rng.choice((F(1), F(1), F(1), F(2, 5), F(1, 5), F(0))), some(1)
                agree(what, model.approve(holon, most, start, last, source, panel),
                      lambda: tree.approve_effect("winter", holon, {(holon, holon.lower()): most}, "can wait", source, True,
                                                  votes(panel), roster, start, last))
            elif what == "withdrawal":
                standing = [o["name"] for o in model.orders if "withdrawn" not in o]
                if standing and rng.random() < F(1, 2):
                    name, panel = rng.choice(standing), some(2)
                    agree(what, model.withdraw(name, panel),
                          lambda: tree.withdraw_order(name, "on reflection", votes(panel), roster))
            else:
                panel, second, name, node = some(2), some(3), f"o{len(model.orders)}", rng.choice(short)
                terms, excuse, x_exc = SHIFT, None, None
                if not shared or rng.random() < F(6, 7):
                    cap = (model.terms(start) or (F(1),))[0] if model.loss else F(1)
                    terms, excuse = rng.choice(CUTS[node]), (source, second, rng.choice(("d0", "d0", "d1")), cap)
                    x_exc = replace(exc(cap, excuse[2]), attested_by=source, review_votes=votes(second),
                                    review_panel=roster)
                    if excuse[2] == "d1" and model.loss and not any(e["doc"] == "d1" for e in model.evidence):
                        x_exc = replace(x_exc, loss_id="winter")
                agree(what, model.order(name, node, terms, start, last, panel, excuse), lambda: tree.issue_panel_order(
                    name, case[node], {(n, n.lower()): v for n, v in terms.items()}, "a division", votes(panel), roster,
                    start, last, x_exc))
        # Most people keep their distance. Now and then someone takes a stake, often only for a round.
        sponsors = {h: (rng.choice(POOL) if rng.random() < F(1, 8) else None) for h in "AB"}
        x = {h: NodeRoundInput(x[h].entities, sponsors={} if s is None else {h.lower(): s}) for h, s in sponsors.items()}
        report = tree.run_round(rnd, steady(x, rnd))
        expected, why = model.settle({h: set() if s is None else {s} for h, s in sponsors.items()})
        seen.update(why)
        if got(report, "A", "B") != expected:
            broken.append(f"r{rnd}: paid {list(map(str, got(report, 'A', 'B')))}, the rules say {list(map(str, expected))} "
                          f"({why}); engine: {[report.nodes[n].panel_order_set_aside for n in short]}")
        if tree.loss_usage("winter") != model.used:
            broken.append(f"r{rnd}: charged {tree.loss_usage('winter')}, the rules say {model.used}")
        if tree.problems(tree.checkpoint()):
            broken.append(f"r{rnd}: ledger")
        waiting = {(c.node_id, c.kind.value) for c, _ in tree.review_queue()}
        if not {(n, kind) for n, kind, r in model.acts if r == rnd} <= waiting:
            broken.append(f"r{rnd}: a cut is not waiting for review")
        for c, _ in tree.review_queue():
            if c.kind.value in ("withheld", "reallocation_cut") and not broken and rng.random() < F(1, 2):
                panel = some(rng.choice((5, 5, 2, 3, 1, 0)))
                agree("review", model.review(c, panel),
                      lambda: tree.complete_review(c.case_id, "looked into", votes(panel), roster))
        if broken:
            break
    return broken, seen


if __name__ == "__main__":
    total, bad = Counter(), 0
    for seed in range(int(sys.argv[1]) if len(sys.argv) > 1 else 500):
        broken, seen = play(seed)
        total += seen
        bad += bool(broken)
        if broken and bad <= 12:
            print(seed, broken[:3])
    print(f"histories that broke a rule: {bad}", dict(sorted(total.items())))
    sys.exit(bool(bad))
