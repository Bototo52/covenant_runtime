"""Causal independence of review (Gate v1.3, Amendment 5 section 5).

An order materially contributes to a deprivation when, for at least one subset of the other orders in force
in that round, settling the round with the order leaves the claimant with a larger cut, or with more of the
cut in the disposition under review (withheld or transferred), than settling it without the order.

Removing one order at a time would miss two orders that are each sufficient. The subset test finds both,
because each one produces the deprivation when the other is absent. An order that only ever reduces a
deprivation never passes the test, so a mitigating panel stays eligible.

Nothing here changes an award, a transfer or a loss debit. Every configuration is settled by the same
solver from the same automatic division and the same opening balances as the round itself.

Every order in force in the round is examined. None is left out as unrelated: an order kept in place in
every comparison could hide a redundant cause, and showing that it cannot would take the same comparisons.
Above the limit no finding is attempted, every order in force is treated as contributing, and the case is
marked for escalation. A computational limit never establishes independence.
"""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from itertools import combinations
from typing import Any, Callable, Collection, Dict, FrozenSet, Mapping, Optional, Sequence, Tuple

from stage_f.recognition import EntityKey

ZERO = Fraction(0)
LIMIT = 12                                   # orders in force: 2**12 = 4,096 cached settlement configurations
WITHHELD, TRANSFERRED = "withheld", "transferred"
Measure = Tuple[Fraction, Fraction, Fraction]         # (cut, withheld part, transferred part)


@dataclass(frozen=True)
class Witness:
    """One pair of settlements that shows a contribution, kept so the finding can be reproduced."""
    order_id: str
    others_present: Tuple[str, ...]          # the other examined orders in force in both settlements
    without: Measure
    with_order: Measure


@dataclass(frozen=True)
class Finding:
    claimant: EntityKey
    kind: str                                # the disposition under review
    amount: Fraction                         # of the claimant's actual cut, the part in that disposition
    examined: Tuple[str, ...]                # every order in force in the round
    contributing: Tuple[str, ...]
    witnesses: Tuple[Witness, ...]
    configurations: int                      # distinct settlements this finding compared
    escalated: bool                          # too many relevant orders: all are treated as contributing

    def terms(self) -> dict:
        """For the ledger. Each witness names two settlements anyone can run again: [cut, withheld, transferred]."""
        return {"claimant": list(self.claimant), "disposition": self.kind, "amount": self.amount,
                "examined": list(self.examined), "contributing": list(self.contributing),
                "witnesses": [{"order": w.order_id, "others_present": list(w.others_present),
                               "without": list(w.without), "with": list(w.with_order)} for w in self.witnesses],
                "configurations": self.configurations, "escalated": self.escalated}


def measure(division: Any, claimant: EntityKey) -> Measure:
    """A claimant's cut below the automatic division, split into what was withheld and what was transferred."""
    cut = max(ZERO, division.auto.get(claimant, ZERO) - division.paid.get(claimant, ZERO))
    moved = sum((m.amount for m in division.transfers if m.donor == claimant), ZERO)
    return cut, cut - moved, moved


class Inquiry:
    """The orders in force in one round, and the round settled again with any subset of them."""

    def __init__(
        self,
        orders: Mapping[str, Any],                              # holon -> order in force (individually admissible)
        settle: Callable[[FrozenSet[str]], Any],                # holons whose orders are in force -> Division
        actual: Any,
        limit: Optional[int] = None,
    ) -> None:
        self.orders = dict(orders)
        self._settle, self.limit = settle, LIMIT if limit is None else limit
        self._cache: Dict[FrozenSet[str], Any] = {frozenset(self.orders): actual}

    def settled(self, holons: Collection[str]) -> Any:
        key = frozenset(holons)
        if key not in self._cache:
            self._cache[key] = self._settle(key)
        return self._cache[key]

    def find(self, claimant: EntityKey, kind: str) -> Finding:
        everyone = frozenset(self.orders)
        actual = measure(self.settled(everyone), claimant)
        index = 1 if kind == WITHHELD else 2
        name = {n: self.orders[n].order_id for n in everyone}
        examined = tuple(sorted(everyone, key=name.__getitem__))     # by order, so holon names do not matter
        ids = tuple(sorted(name.values()))
        if len(examined) > self.limit:
            return Finding(claimant, kind, actual[index], ids, ids, (), 1, True)
        seen = {everyone}
        witnesses = []
        for x in examined:
            rest = [n for n in examined if n != x]
            found = None
            for size in range(len(rest) + 1):                    # the smallest witness, in a fixed order
                for others in combinations(rest, size):
                    base = frozenset(others)
                    seen.update((base, base | {x}))
                    without, with_x = (measure(self.settled(c), claimant) for c in (base, base | {x}))
                    if with_x[0] > without[0] or with_x[index] > without[index]:
                        found = Witness(name[x], tuple(sorted(name[n] for n in others)), without, with_x)
                        break
                if found:
                    break
            if found:
                witnesses.append(found)
        witnesses.sort(key=lambda w: w.order_id)
        return Finding(claimant, kind, actual[index], ids, tuple(w.order_id for w in witnesses), tuple(witnesses),
                       len(seen), False)


def contributors(findings: Sequence[Finding]) -> FrozenSet[str]:
    return frozenset(o for f in findings for o in f.contributing)


def review_categories(findings: Sequence[Finding], barred: Collection[str]) -> dict:
    """Partition the existing bar without changing case acts or findings."""
    witnessed = {w.order_id for f in findings if not f.escalated for w in f.witnesses}
    precautionary = {oid for f in findings if f.escalated for oid in f.examined}
    overlap = set(barred) - witnessed - precautionary
    return {"contributing_orders": sorted(witnessed),
            "overlap_excluded_orders": sorted(overlap),
            "precautionary_orders": sorted(precautionary)}
