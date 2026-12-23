"""Stage A v0.2.1 candidate. Standalone reference implementation.

Preserves v0.2's public interface and proportional emergency policy. Inputs
are normalized to finite binary64 numbers. All decisions and shares use
exact arithmetic on those numbers. Public amounts are rounded separately.
This is a research reference, not an indivisible-credit settlement ledger.
Free bids, incompatible targets and unfunded forks remain open questions.
"""
from __future__ import annotations

from fractions import Fraction
import math
import sys
from dataclasses import dataclass
from enum import Enum
from numbers import Real
from types import MappingProxyType
from typing import Mapping


class Regime(str, Enum):
    ABUNDANT = "abundant"      # all surplus demand is met
    BINDING = "binding"        # floors are met, surplus is rationed
    INFEASIBLE = "infeasible"  # capacity cannot cover the floors


@dataclass(frozen=True)
class AllocationResult:
    regime: Regime
    allocations: Mapping[str, float]
    floor_shortfalls: Mapping[str, float]
    total_shortfall: float
    surplus_available: float
    total_surplus_demand: float  # reported as the largest float if the true sum overflows


def _check(name: str, value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, Real):
        raise ValueError(f"{name} must be a real number")
    try:
        number = float(value)
    except OverflowError:
        raise ValueError(f"{name} is too large") from None
    if not math.isfinite(number) or number < 0.0:
        raise ValueError(f"{name} must be finite and non-negative")
    return number



_MAX = Fraction(sys.float_info.max)


def _quantity(name, value):
    return Fraction(_check(name, value))


def allocate(
    capacity: float,
    floors: Mapping[str, float],
    bids: Mapping[str, float],
) -> AllocationResult:
    """Allocate a single round. Bids are total requests, including floors.

    A total shortfall that exceeds binary64 range is rejected. Aggregate
    surplus demand is capped for display only. Deficits are computed before
    rounding the allocations, so visible differences may round differently.
    """
    c = _quantity("capacity", capacity)
    if not isinstance(floors, Mapping) or not isinstance(bids, Mapping):
        raise ValueError("floors and bids must be mappings")
    if floors.keys() != bids.keys():
        raise ValueError("floors and bids must name the same entities")
    f = {i: _quantity(f"floor for {i!r}", v) for i, v in floors.items()}
    d = {i: max(Fraction(0), _quantity(f"bid for {i!r}", bids[i]) - v)
         for i, v in f.items()}
    need = sum(f.values(), Fraction(0))
    demand = sum(d.values(), Fraction(0))
    deficit = max(Fraction(0), need - c)
    surplus = max(Fraction(0), c - need)
    if deficit > _MAX:
        raise ValueError("total shortfall exceeds binary64 range")
    if deficit:
        regime = Regime.INFEASIBLE
        x = {i: v * c / need for i, v in f.items()}
        loss = {i: float(v * deficit / need) for i, v in f.items()}
    else:
        regime = Regime.BINDING if demand > surplus else Regime.ABUNDANT
        ratio = surplus / demand if demand > surplus else Fraction(1)
        x = {i: v + d[i] * ratio for i, v in f.items()}
        loss = {i: 0.0 for i in f}
    return AllocationResult(
        regime, MappingProxyType({i: float(v) for i, v in x.items()}),
        MappingProxyType(loss), float(deficit), float(surplus),
        float(min(demand, _MAX)),
    )


def bid_for_target(
    floor: float,
    target_surplus: float,
    competing_demand: float,
    surplus_available: float,
) -> float:
    """Reply to fixed rivals using their actual aggregate surplus demand.

    Test the nearest representable bids bracketing the mathematical reply.
    Require a positive target to deliver positive surplus within 8 ulps of
    the target before rounding the final allocation. Do not pass a saturated
    display total as the actual rival demand.
    """
    f = _quantity("floor", floor)
    t = _quantity("target_surplus", target_surplus)
    r = _quantity("competing_demand", competing_demand)
    s = _quantity("surplus_available", surplus_available)
    if not t:
        return float(f)
    if t > s or (t == s and r):
        raise ValueError("target_surplus is not attainable")
    ideal = f + (t if r <= s - t else t * r / (s - t))
    if ideal > _MAX:
        raise ValueError("required bid exceeds binary64 range")
    near = float(ideal)
    direction = math.inf if Fraction(near) < ideal else -math.inf
    tolerance = 8 * Fraction(math.ulp(float(t)))
    for candidate in (near, math.nextafter(near, direction)):
        if not math.isfinite(candidate):
            continue
        d = Fraction(candidate) - f
        if d > 0:
            received = d if d + r <= s else d * s / (d + r)
            if abs(received - t) <= tolerance:
                return candidate
    raise ValueError("no sufficiently accurate binary64 bid for this target")
