"""Replay the standard random order trees and check every causal finding by a separate route.

    PYTHONPATH=. python3 -B tests/random_causal.py [trees] [first seed] [workers]

The trees are exactly those of tests/random_orders.play. For each round that leaves a deprivation for
review, every finding in the ledger is checked against whole rounds prepared again from the state before
the round, with the orders of the absent holons taken off the file. That route shares no code with the
subset solver in stage_f/causation.py beyond the round itself.

  1. Each witness reproduces: both settlements give the recorded cut, withheld part and transferred part.
  2. A witness really shows a contribution.
  3. Removing one order alone never reveals a contributor the finding missed.
  4. The contributing orders on record include every order the finding names.
  5. Every seat of every contributing order is barred from the case. Everyone the round's record excludes
     is refused. Where the round is the only one of the case still waiting for review, the two lists match.
"""
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import copy
from fractions import Fraction as F
import sys

from stage_f.coupling import HolonTree
from stage_f.holon import CaseKind
from tests import random_orders

KINDS = {"withheld": CaseKind.WITHHELD, "reallocation_cut": CaseKind.REALLOCATION_CUT}


def check(seed):
    broken, seen = [], Counter()
    real = HolonTree.run_round

    def traced(self, rnd, inputs, *args, **kwargs):
        if self.state.round_num == rnd:                       # the exact retry the suite makes on purpose
            return real(self, rnd, inputs, *args, **kwargs)
        before = copy.copy(self)
        before.orders = list(self.orders)
        rep = real(self, rnd, inputs, *args, **kwargs)
        book = {o.order_id: o for o in self.orders}
        cache = {}

        def prepared(absent):
            """The same round from the same state, without any order filed for the absent holons."""
            if absent not in cache:
                trial = copy.copy(before)
                trial.orders = [o for o in before.orders if o.node_id not in absent]
                cache[absent] = trial._prepare(rnd, inputs, "trial", "trial").report
            return cache[absent]

        def measured(examined, present, claimant, auto):
            report = prepared(frozenset(book[o].node_id for o in examined if o not in present))
            cut = max(F(0), auto - report.nodes[claimant[0]].awards[claimant[1]].preservation)
            moved = sum((amount for n in report.nodes.values()
                         for _, donor, _, amount in n.record.payload["preservation_transfers"] if donor == claimant), F(0))
            return [cut, cut - moved, moved]

        for node_id, node in rep.nodes.items():
            for rec in node.record.payload.get("causal_review", ()):
                case = next(c for c in node.open_cases if c.kind is KINDS[rec["case"]])
                status = self.review_eligibility(case.case_id, ())
                waiting = {r for r, _, _ in case.acts if r >= self._waiting_since(case)}
                seen["cases"] += 1
                seen["cases with earlier rounds also waiting"] += waiting != {rnd}
                if not set(rec["review_exclusions"]) <= set(status["barred"]) or (
                        waiting == {rnd} and set(status["barred"]) != set(rec["review_exclusions"])):
                    broken.append(f"{seed} r{rnd} {node_id}: exclusions on record differ from those enforced")
                for found in rec["determination"]:
                    seen["findings"] += 1
                    k = tuple(found["claimant"])
                    index = 1 if found["disposition"] == "withheld" else 2
                    if found["escalated"]:
                        seen["escalated"] += 1
                        continue
                    examined = found["examined"]
                    auto = prepared(frozenset(book[o].node_id for o in examined)).nodes[k[0]].awards[k[1]].preservation
                    for w in found["witnesses"]:
                        seen["witnesses"] += 1
                        a = measured(examined, w["others_present"], k, auto)
                        b = measured(examined, [*w["others_present"], w["order"]], k, auto)
                        if (a, b) != (w["without"], w["with"]):
                            broken.append(f"{seed} r{rnd} {k}: witness for {w['order']} does not reproduce")
                        if not (b[0] > a[0] or b[index] > a[index]):
                            broken.append(f"{seed} r{rnd} {k}: witness for {w['order']} shows no contribution")
                    whole = measured(examined, examined, k, auto)
                    if whole[index] != found["amount"]:
                        broken.append(f"{seed} r{rnd} {k}: the round itself does not reproduce")
                    for x in examined:
                        less = measured(examined, [o for o in examined if o != x], k, auto)
                        if (whole[0] > less[0] or whole[index] > less[index]) and x not in found["contributing"]:
                            broken.append(f"{seed} r{rnd} {k}: {x} matters alone but was not found")
                    seen["orders examined"] += len(examined)
                    seen["contributing"] += len(found["contributing"])
                    seen["found only by a smaller subset"] += sum(
                        1 for w in found["witnesses"] if len(w["others_present"]) < len(examined) - 1
                        and not (lambda less: whole[0] > less[0] or whole[index] > less[index])(
                            measured(examined, [o for o in examined if o != w["order"]], k, auto)))
                    if not set(found["contributing"]) <= set(rec["contributing_orders"]):
                        broken.append(f"{seed} r{rnd} {k}: a contributor is missing from the record")
                categories = [rec[k] for k in ("contributing_orders", "overlap_excluded_orders", "precautionary_orders")]
                union = set().union(*categories)
                if len(union) != sum(map(len, categories)):
                    broken.append(f"{seed} r{rnd}: duplicated review exclusion")
                if union != {name for r,kind,name in case.acts if r == rnd and kind == "order"}:
                    broken.append(f"{seed} r{rnd}: order categories differ from acts")
                for oid in union:
                    if not set(book[oid].seats) <= set(status["barred"]):
                        broken.append(f"{seed} r{rnd} {node_id}: a seat of {oid} may review the case")
        return rep

    HolonTree.run_round = traced
    try:
        broken += random_orders.play(seed)[0]
    finally:
        HolonTree.run_round = real
    return broken, seen


def main():
    count = int(sys.argv[1]) if len(sys.argv) > 1 else 3000
    first = int(sys.argv[2]) if len(sys.argv) > 2 else 0
    workers = int(sys.argv[3]) if len(sys.argv) > 3 else 2
    total, bad = Counter(), 0
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for seed, (broken, seen) in zip(range(first, first + count),
                                        pool.map(check, range(first, first + count), chunksize=10)):
            total += seen
            if broken:
                print(seed, broken[:3], flush=True)
                bad += 1
    print(f"trees with a causal finding that failed a check: {bad} of {count} {dict(sorted(total.items()))}")
    return bad


if __name__ == "__main__":
    sys.exit(bool(main()))
