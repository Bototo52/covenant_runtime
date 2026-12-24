"""Random trees with several panel orders at once, checked against rules written without the engine's own code.

Used by test_stage_f_interactions.py. Run alone for a longer search:
    PYTHONPATH=. python3 -B tests/random_orders.py 2000
The measure in every round is the same tree, in the same state, with no orders at all. Losses go through the
shared register. In even-numbered trees every loss is registered and approved, so that most orders apply and meet
each other. In odd ones approvals, amendments and missing registrations come at random. The test keeps its own
record of all three. Since v0.18 about a third of the orders ask for more than their holon's automatic total, so
branches compete for supply the automatic division leaves free, and every round must still settle.
"""
from __future__ import annotations

from collections import Counter
import copy
from fractions import Fraction as F
from itertools import combinations
import random
import sys
from typing import Dict, List, Optional, Tuple

from stage_f.coupling import ContinuityException
from stage_f.holon import SHORTAGES
from tests.stage_f_fixtures import (
    APPEAL_VOTES, FRESH_VOTES, APPROVAL_VOTES, PANEL, REGISTRAR_VOTES, REVIEW_PANEL, REVIEW_VOTES, VOTES, Holon, HolonTree, NodeRoundInput,
    commons, family, person, recognize, with_shock,
)

SHAPES = (
    ("root", (("mid", ("A", "B")), "C")),
    ("root", (("mid", ("A", "B")), ("side", ("C", "D")))),
    ("root", (("mid", (("inner", ("A", "B")), "C")), "D")),
    ("root", ("A", "B", "C")),
)


def build(shape, rng, scarce):
    name, kids = (shape, ()) if isinstance(shape, str) else shape
    tight = bool(kids) or rng.random() < F(1, 4)
    stock = 20 + F(rng.randint(2, 10), 4) * (2 if name == "root" else 1) if tight else F(100)
    if tight:
        scarce.append(name)
    return Holon(name, tuple(build(k, rng, scarce) for k in kids), commons(stock))


def leaves(shape):
    return [shape] if isinstance(shape, str) else [n for k in shape[1] for n in leaves(k)]


def allocation(rng, keys, need, whole, room):
    """A lawful division of `room`, favoring some claimants at random."""
    out, left = {}, room
    for k in rng.sample(keys, len(keys)):
        if k in whole:
            give = need[k] if need[k] <= left and rng.random() < F(2, 3) else F(0)
        else:
            give = min(need[k], left) * F(rng.randint(1, 4), 4)
        out[k] = give
        left -= give
    return out


def play(seed: int, rounds: int = 4) -> Tuple[List[str], Counter]:
    """Return (rules broken, what was exercised)."""
    rng, broken, seen, scarce = random.Random(seed), [], Counter(), []
    shape = rng.choice(SHAPES)
    tree = HolonTree(build(shape, rng, scarce))
    doubtful = seed % 2 == 1
    t = tree.topology
    people = {n: tuple(person(f"{n.lower()}{i}", F(rng.randint(2, 8), 4), 0, 0, rng.random() < F(1, 2))
                       for i in range(rng.randint(1, 2))) for n in leaves(shape)}
    recognize(tree, {n: NodeRoundInput(p) for n, p in people.items()})
    # Some all-or-nothing claimants now say they need twice what was recognized. Nobody has settled that yet.
    unsure = {(n, e.entity_id) for n, p in people.items() for e in p
              if e.preservation_indivisible and rng.random() < F(1, 2)}
    need = {(n, e.entity_id): F(e.preservation_cost) for n, p in people.items() for e in p}
    whole = {(n, e.entity_id) for n, p in people.items() for e in p if e.preservation_indivisible}
    x = {n: NodeRoundInput(tuple(person(e.entity_id, e.preservation_cost * (2 if (n, e.entity_id) in unsure else 1),
                                        0, 0, e.preservation_indivisible) for e in p)) for n, p in people.items()}
    inside = {n: [k for k in need if k[0] in t.subtree[n]] for n in scarce}
    verified = {n: [k for k in keys if k not in unsure] for n, keys in inside.items()}
    filed: Dict[str, List[Tuple[int, F, int]]] = {}            # loss -> (from round, ceiling, last round) as decided
    agreed: Dict[Tuple[str, Tuple[str, str]], List[Tuple[int, int, F]]] = {}   # what each claimant may lose, as decided
    tree_before: Dict[Tuple[str, str], F] = {}
    serial = 0

    def ceiling(loss, rnd) -> Optional[F]:
        """The latest decision that has started, if it has not ended."""
        started = [(most, last) for start, most, last in filed.get(loss, ()) if start <= rnd]
        return started[-1][0] if started and rnd <= started[-1][1] else None

    def allowed(loss, k, rnd) -> F:
        started = [(last, most) for start, last, most in agreed.get((loss, k), ()) if start <= rnd]
        return started[-1][1] if started and rnd <= started[-1][0] else F(0)

    def steady(rnd):
        """Shocks that return every commons to where it opened, so a shortage lasts."""
        inputs = {n: x.get(n, NodeRoundInput()) for n in t.order}
        for _ in range(2):                                     # growth does not depend on the shock
            rep = tree._prepare(rnd, inputs, "trial", "trial").report
            for n in scarce:
                step = rep.nodes[n].flow.step
                before = step.post_extraction_stock + step.growth
                inputs[n] = NodeRoundInput(inputs[n].entities, shock=min(F(0), step.opening_stock - before))
        return inputs

    for rnd in range(1, rounds + 1):
        inputs = steady(rnd)
        plain = copy.copy(tree)
        plain.orders = []
        auto = {k: a.preservation for n, r in plain._prepare(rnd, inputs, "plain", "plain").report.nodes.items()
                for k, a in (((n, e), a) for e, a in r.awards.items())}
        late = set()                                           # orders with a cut whose review is past its deadline
        for c, _ in tree.review_queue():
            if c.kind.value in ("withheld", "reallocation_cut"):
                since = c.first_event_after(max((v.completed_after_round for v in tree.reviews if v.case_id == c.case_id),
                                                default=None))
                late |= {name for r, kind, name in c.acts if kind == "order" and r >= since and rnd > c.due_after(r)}
        rep = tree.run_round(rnd, inputs)
        if tree.run_round(rnd, inputs) is not rep or tree.problems(tree.checkpoint()):
            broken.append(f"r{rnd}: retry or ledger")
        paid = {(n, e): a.preservation for n, r in rep.nodes.items() for e, a in r.awards.items()}
        book = {o.order_id: o for o in tree.orders}
        applied = {n: book[rep.nodes[n].panel_order_applied] for n in scarce if rep.nodes[n].panel_order_applied}
        # 9. No commons pays more preservation than its plan authorized (Amendment 4 section 2).
        for n in t.order:
            flow = rep.nodes[n].flow
            if flow is not None and flow.preservation_paid > flow.plan.preservation_capacity:
                broken.append(f"r{rnd}: {n} paid preservation beyond its authorized supply")
        # 10. Branches draw more than the automatic division only from supply it leaves free (section 1).
        tops = [m for m in applied if not any(a in applied for a in t.ancestors[m][1:])]
        for g in t.order:
            flow = rep.nodes[g].flow
            if flow is None:
                continue
            extra = sum((max(F(0), sum((paid[k] - auto[k] for k in inside[m]), F(0)))
                         for m in tops if g in t.ancestors[m]), F(0))
            if extra > flow.plan.preservation_capacity - sum((v for k, v in auto.items() if k[0] in t.subtree[g]), F(0)):
                broken.append(f"r{rnd}: orders under {g} drew more than the supply left free")
            seen["orders drew free supply"] += extra > 0
        seen["referred: shared supply"] += any("together want" in (rep.nodes[n].panel_order_set_aside or "")
                                               for n in scarce)
        used = {n: o for n, o in applied.items() if o.exception is not None and rep.nodes[n].exception_cost > 0}
        if late & {o.order_id for o in applied.values()}:
            broken.append(f"r{rnd}: an order acted while the review of one of its cuts was overdue")
        seen["waits: review overdue"] += any("overdue" in (rep.nodes[n].panel_order_set_aside or "") for n in scarce)

        def lost(keys):
            return sum((auto[k] - paid[k] for k in keys), F(0))

        # 1. Nothing outside the holons whose orders apply is touched.
        if any(paid[k] != auto[k] for k in need if not any(a in applied for a in t.ancestors[k[0]])):
            broken.append(f"r{rnd}: an order changed an award outside its holon")
        # 2. A holon with no exception in use at, above or below it misses nothing of what is verified,
        #    unless an order above has moved it to other verified needs.
        covered = {k for n in used for k in inside[n]}
        if lost([k for k in verified["root"] if k not in covered]) > 0:
            broken.append(f"r{rnd}: verified need outside every exception went short")
        if not used and lost(inside["root"]) > 0:
            broken.append(f"r{rnd}: supply withheld with no exception in use")
        for n in scarce:
            mine = [m for m in used if n in t.ancestors[m]]
            outer = [m for m in mine if not any(a in mine for a in t.ancestors[m][1:])]
            if n in applied and not any(a in applied for a in t.ancestors[n][1:]):
                # 3. What is missed is never more than the exceptions in use say it cost.
                if max(lost(inside[n]), lost(verified[n])) > sum(rep.nodes[m].exception_cost for m in mine):
                    broken.append(f"r{rnd}: {n} missed more than its exceptions account for")
                if lost(inside[n]) > sum(rep.nodes[m].kept_back for m in outer):
                    broken.append(f"r{rnd}: {n} supply went missing without being recorded as kept back")
                # Sibling isolation: no top-level applied subtree may absorb supply withheld by a disjoint sibling.
                grows = sum(applied[n].allocations.values(), F(0)) > sum((auto[k] for k in inside[n]), F(0))
                if not mine and not grows and any(m not in t.subtree[n] and n not in t.subtree[m] for m in used):
                    seen["sibling beside exception"] += 1
                    if lost(inside[n]) < 0:
                        broken.append(f"r{rnd}: {n} absorbed supply withheld by a sibling's exception")
        # 4. A cost is real, and never more than the holon missed.
        for n in used:
            cost = rep.nodes[n].exception_cost
            if cost > max(lost(inside[n]), lost(verified[n])):
                broken.append(f"r{rnd}: {n} was charged for more than it missed")
            seen["exception used"] += 1
            seen["exception displaced a verified need"] += lost(verified[n]) > max(F(0), lost(inside[n]))
        # 5. Within a loss: overlapping costs count once, separate ones add up.
        for loss in {o.loss_id for o in used.values()}:
            mine = [n for n, o in used.items() if o.loss_id == loss]
            count = sum((dict(tree.state.nodes[n].withheld_for_loss).get(loss, F(0))
                         - tree_before.get((n, loss), F(0)) for n in mine), F(0))
            costs = {n: rep.nodes[n].exception_cost for n in mine}
            apart = max(sum(costs[n] for n in group) for size in range(1, len(mine) + 1)
                        for group in combinations(mine, size)
                        if not any(a != b and a in t.ancestors[b] for a in group for b in group))
            if not apart <= count <= sum(costs.values()):
                broken.append(f"r{rnd}: {loss} counted {count}, costs {list(map(str, costs.values()))}")
            nested = any(a != b and a in t.ancestors[b] for a in mine for b in mine)
            seen["one loss, nested holons"] += nested
            seen["nested and partly overlapping"] += nested and apart < count < sum(costs.values())
            seen["one loss, separate holons"] += any(
                a not in t.ancestors[b] and b not in t.ancestors[a] for a, b in combinations(mine, 2))
        tree_before = {(n, loss): v for n, s in tree.state.nodes.items() for loss, v in s.withheld_for_loss}
        # 6. No loss is used without authority in force this round, or up to its ceiling.
        for loss in {o.loss_id for o in used.values()}:
            most = ceiling(loss, rnd)
            if most is None or sum((v for (_, l), v in tree_before.items() if l == loss), F(0)) >= most:
                broken.append(f"r{rnd}: {loss} used beyond its authority")
        for n in scarce:
            o = next((o for o in reversed(tree.orders) if o.node_id == n and o.first_round <= rnd <= o.last_round), None)
            if n in used and o.exception.evidence_digest == "rumor":
                broken.append(f"r{rnd}: {n} used an unregistered loss")
            why = rep.nodes[n].panel_order_set_aside or ""
            for part in ("no registered loss", "not in force", "no approval", "ceiling"):
                seen[f"waits: {part}"] += part in why
        # 8. Nobody goes shorter for an exception than their own holon agreed to.
        for n, o in used.items():
            for k in inside[n]:
                if k[0] != n and not any(m != n and m in applied for m in t.ancestors[k[0]]):
                    if auto[k] - paid[k] > allowed(o.loss_id, k, rnd):
                        broken.append(f"r{rnd}: {k} went short without approval")
                    seen["approved cut"] += auto[k] > paid[k]
        # 7. Every use is waiting for review, or reviewed after it happened.
        waiting = {c.case_id for c, _ in tree.review_queue()}
        for n in used:
            if not any(c.kind.value == "withheld" and c.case_id in waiting for c in tree.state.nodes[n].open_cases):
                broken.append(f"r{rnd}: use in {n} is not waiting for review")
        for n in t.order:
            if rep.nodes[n].reallocation_cuts:
                seen["ordinary reallocation cut"] += 1
                if not any(c.kind.value == "reallocation_cut" and c.case_id in waiting
                           and rnd in c.events and c.due_after(rnd) == rnd
                           for c in tree.state.nodes[n].open_cases):
                    broken.append(f"r{rnd}: reallocation cut in {n} missing expedited review")
        for c, _ in tree.review_queue():
            if rng.random() < F(1, 3):
                tree.complete_review(c.case_id, "reviewed", REVIEW_VOTES, REVIEW_PANEL)
        seen["orders nested"] += any(a != b and a in t.ancestors[b] for a in applied for b in applied)
        seen["order set aside"] += any(rep.nodes[n].panel_order_set_aside for n in scarce)
        seen["verified and unconfirmed compete"] += bool(unsure) and any(paid[k] < need[k] for k in need)

        for loss in filed:                                     # a later decision about a loss, some of them dated ahead
            if doubtful and rng.random() < F(1, 6):
                start, most = rnd + rng.randint(1, 2), F(rng.randint(2, 16), 4)
                last = rng.choice((99, start, start - 1))
                tree.amend_loss_ceiling(loss, most, "a new forecast", FRESH_VOTES, PANEL, start, last)
                filed[loss].append((start, most, last))
                seen["amendment"] += 1
        for n in scarce:
            case = next((c for c in tree.state.nodes[n].open_cases if c.kind in SHORTAGES), None)
            if case is None or rnd == rounds or rng.random() < F(1, 5):
                continue
            serial += 1
            exception = None
            if rng.random() < F(2, 3):
                loss = "rumor" if doubtful and rng.random() < F(1, 6) else rng.choice(("winter", "flood"))
                if loss not in filed and loss != "rumor":
                    filed[loss] = [(rnd + 1, F(rng.randint(2, 16), 4), 99)]
                    tree.register_loss(loss, filed[loss][0][1], "preservation units", "a greater loss", (loss,), rnd + 1,
                                       rng.choice(t.order), "lab", True, REGISTRAR_VOTES, PANEL, last_round=99)
                for k in inside[n] if loss in filed else ():
                    if k[0] != n and (not doubtful or rng.random() < F(7, 8)):
                        start, last = rnd + 1, rng.choice((99, 99, rnd + 1)) if doubtful else 99
                        most = rng.choice((F(9), F(9), F(rng.randint(0, 4), 4))) if doubtful else F(9)
                        tree.approve_effect(loss, k[0], {k: most}, "can wait", "lab", True, APPROVAL_VOTES, PANEL, start, last)
                        agreed.setdefault((loss, k), []).append((start, last, most))
                exception = ContinuityException(ceiling(loss, rnd + 1) or F(1), "a greater loss of continuity", loss, "lab",
                                                True, True, APPEAL_VOTES, PANEL)
            room = sum((auto[k] for k in inside[n]), F(0))
            if rng.random() < F(1, 3):                         # v0.18: ask beyond the automatic total
                room += F(rng.randint(1, 4), 4)
                seen["order asked beyond automatic total"] += 1
            terms = allocation(rng, inside[n], need, whole, room)
            if any(terms.values()):
                last = rnd + rng.randint(1, 3)
                proper = exception is None or loss not in filed or all(
                    ceiling(loss, r) is not None for r in range(rnd + 1, last + 1))
                try:
                    tree.issue_panel_order(f"o{serial}", case.case_id, terms, "a division", VOTES, PANEL, rnd + 1, last,
                                           exception)
                except ValueError:                             # the loss is over, or has a gap the order would span
                    seen["order refused"] += 1
                    if proper:
                        broken.append(f"r{rnd}: a proper order was refused")
                else:
                    if not proper:
                        broken.append(f"r{rnd}: an order outlasting its loss was accepted")
    return broken, seen


def compete(seed: int) -> Tuple[List[str], Counter]:
    """Sibling orders that want supply the automatic division leaves free at their shared root (Amendment 4).

    Each child has a small and a large all-or-nothing claim in a commons where the large one fits alone but not
    after the small one. An outsider's claim takes up more of the root. Each order moves its holon's preservation
    from the small claim to the large one. The rule, written here without the engine's code: if the orders that
    apply alone together want more than the root leaves free, each of them that wants more is set aside and its
    holon gets the automatic division; otherwise each pays what it would alone. Filing order and holon names
    change nothing, every round settles, and no commons pays more than its plan authorized.
    """
    rng, broken, seen = random.Random(seed), [], Counter()
    names = rng.sample("PQRSTUVW", rng.randint(2, 3) + 1)
    kids, outsider = names[:-1], names[-1]
    small = {n: F(rng.randint(1, 4), 10) for n in kids}
    large = {n: small[n] + F(rng.randint(1, 3), 10) for n in kids}
    room = {n: large[n] + F(rng.randint(0, int(small[n] * 10) - 1), 10) for n in kids}   # large fits, both do not
    root_room = sum(small.values(), F(0)) + F(rng.randint(0, 15), 10)
    people = {n: (person(f"{n.lower()}s", small[n], 0, 0, True), person(f"{n.lower()}l", large[n], 0, 0, True))
              for n in kids}
    people[outsider] = (person(f"{outsider.lower()}o", F(rng.randint(2, 6), 10), 0, 0, True),)
    target = {"root": 20 + root_room, **{n: 20 + room[n] for n in kids}}
    panels = dict(zip(kids, (VOTES, FRESH_VOTES, APPEAL_VOTES)))

    def build(shocks):
        t, x = family(commons(20 + root_room), people, {n: commons(20 + room[n]) for n in kids})
        data = dict(x)
        for n, v in shocks.items():
            data = with_shock(data, n, v)
        return t, x, data

    t0, _, d0 = build({})
    opening = t0.run_round(1, d0)
    shocks = {n: target[n] - opening.nodes[n].flow.step.closing_stock for n in target}

    def run(filed):
        t, x, data = build(shocks)
        first = t.run_round(1, data)
        for n in filed:
            case = next((c for c in first.nodes[n].open_cases if c.kind in SHORTAGES), None)
            if case is None:
                return None
            t.issue_panel_order(f"o{n}", case.case_id, {(n, f"{n.lower()}s"): F(0), (n, f"{n.lower()}l"): large[n]},
                                "growth", panels[n], PANEL, 2, 2)
        rep = t.run_round(2, x)
        if t.run_round(2, x) is not rep or t.problems(t.checkpoint()):
            broken.append("retry or ledger")
        for n, node in rep.nodes.items():
            if node.flow is not None and node.flow.preservation_paid > node.flow.plan.preservation_capacity:
                broken.append(f"{n} paid preservation beyond its authorized supply")
        return rep

    auto = run([])
    if any(run([n]) is None for n in kids):
        return broken, seen                                    # a child was not short, so nothing could be filed
    filed = rng.sample(kids, rng.randint(2, len(kids)))
    alone = {n: run([n]) for n in filed}
    works = [n for n in filed if alone[n].nodes[n].panel_order_applied]
    extra = {n: alone[n].nodes[n].delivered_total - auto.nodes[n].delivered_total for n in works}
    free = auto.nodes["root"].flow.plan.preservation_capacity - auto.nodes["root"].flow.preservation_paid
    wanting = [n for n in works if extra[n] > 0]
    referred = sum((extra[n] for n in wanting), F(0)) > free
    expected = {n: (alone[n] if n in works and not (referred and n in wanting) else auto).nodes[n].delivered_total
                for n in names}
    seen["competition: referred" if referred else "competition: all fit"] += len(wanting) > 1
    for order in (filed, filed[::-1]):
        try:
            rep = run(order)
        except Exception as e:                                 # the round could not be settled at all
            broken.append(f"{'+'.join(order)}: round not settled: {type(e).__name__}: {e}")
            continue
        got = {n: rep.nodes[n].delivered_total for n in names}
        if got != expected:
            broken.append(f"{'+'.join(order)}: delivered {got}, rule says {expected}")
        applied = {n for n in filed if rep.nodes[n].panel_order_applied}
        if applied != {n for n in works if not (referred and n in wanting)}:
            broken.append(f"{'+'.join(order)}: applied {sorted(applied)}")
    return broken, seen


if __name__ == "__main__":
    total, bad = Counter(), 0
    for seed in range(int(sys.argv[1]) if len(sys.argv) > 1 else 500):
        try:
            broken, seen = play(seed)
            more, also = compete(seed)
            broken, seen = broken + more, seen + also
        except Exception as e:                                 # a round that cannot be settled at all
            broken, seen = [f"{type(e).__name__}: {e}"], Counter()
        total += seen
        bad += bool(broken)
        if broken and bad <= 12:
            print(seed, broken[:3])
    print(f"trees with a broken rule: {bad}", dict(total))
    sys.exit(bool(bad))
