"""Physical preservation changes from one immutable automatic division.

Each branch is matched independently. A transfer is recorded once at the lowest
jurisdiction able to match it. An unmatched gain is newly used supply. A
remaining cut needs separate authority before it can become a withholding.
"""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from typing import Mapping, Sequence
from stage_f.recognition import EntityKey

ZERO = Fraction()
Table = Mapping[EntityKey, Fraction]


@dataclass(frozen=True)
class Transfer:
    jurisdiction: str
    order_id: str
    donor: EntityKey
    recipient: EntityKey
    amount: Fraction


def match(ancestors: Mapping[str, tuple[str, ...]], auto: Table, paid: Table,
          applied: Mapping[str, str], cover: Table) -> tuple[tuple[Transfer, ...], dict, dict]:
    """Match equal-tier shares proportionally, independent of names and filing order.

    At one tier, cuts without withholding authority need a recipient first.
    Higher tiers only see residuals. Chains with no applied order cannot trade.
    """
    cuts = {k: auto[k] - paid[k] for k in auto if auto[k] > paid[k]}
    gains = {k: paid[k] - auto[k] for k in auto if paid[k] > auto[k]}
    if not cuts:
        return (), {}, gains
    groups = {}
    for k in cuts.keys() | gains.keys():
        for n in ancestors[k[0]]:
            if any(a in applied for a in ancestors[n]):
                groups.setdefault(n, []).append(k)
    moves = []
    for n in sorted(groups, key=lambda h: (-len(ancestors[h]), h)):
        keys = sorted(groups[n])
        oid = next(applied[a] for a in ancestors[n] if a in applied)
        for required in (True, False):
            supply = {k: (max(ZERO, cuts[k] - cover.get(k, ZERO)) if required else cuts[k])
                      for k in keys if cuts.get(k, ZERO)}
            demand = {k: gains[k] for k in keys if gains.get(k, ZERO)}
            s, d = sum(supply.values(), ZERO), sum(demand.values(), ZERO)
            if not s or not d:
                continue
            for donor, available in supply.items():
                if not available:
                    continue
                for recipient, wanted in demand.items():
                    amount = available * wanted / max(s, d)
                    cuts[donor] -= amount
                    gains[recipient] -= amount
                    moves.append(Transfer(n, oid, donor, recipient, amount))
    return tuple(moves), {k:v for k,v in cuts.items() if v}, {k:v for k,v in gains.items() if v}


def verify(ancestors, auto: Table, paid: Table, applied, moves: Sequence[Transfer],
           held: Table, additional: Table) -> None:
    """Independently reconcile each endpoint and each branch before publication."""
    outgoing, incoming = dict(held), dict(additional)
    if any(x < 0 for x in (*held.values(), *additional.values())):
        raise ArithmeticError("negative preservation residual")
    for m in moves:
        path = ancestors[m.jurisdiction]
        if (m.amount <= 0 or m.jurisdiction not in ancestors[m.donor[0]]
                or m.jurisdiction not in ancestors[m.recipient[0]]
                or m.order_id != next((applied[a] for a in path if a in applied), None)):
            raise ArithmeticError("invalid preservation transfer path")
        outgoing[m.donor] = outgoing.get(m.donor, ZERO) + m.amount
        incoming[m.recipient] = incoming.get(m.recipient, ZERO) + m.amount
    directions = {}
    for k in auto:
        if (outgoing.get(k, ZERO) != max(ZERO, auto[k]-paid[k])
                or incoming.get(k, ZERO) != max(ZERO, paid[k]-auto[k])):
            raise ArithmeticError(f"unreconciled preservation change for {k}")
        for a in ancestors[k[0]]:
            if a in applied:
                top = a
            else:
                continue
            if not any(p in applied for p in ancestors[a][1:]):
                directions.setdefault(top, set()).add((k in held, k in additional))
    if any({(True,False), (False,True)} <= seen for seen in directions.values()):
        raise ArithmeticError("new supply and withholding left in one matched branch")
