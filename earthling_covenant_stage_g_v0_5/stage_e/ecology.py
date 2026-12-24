"""Stage E: Pure physical ecosystem dynamics and exact-Fraction mass conservation.

Separates physical stock dynamics from protective governance rules so research
comparisons can disable the capacity controller under identical initial conditions,
regeneration, demand, and exogenous shocks. Never clamps low closing stock upward
to the constitutional minimum.
"""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction


@dataclass(frozen=True)
class EcologyFaultConfig:
    use_float_growth: bool = False          # SE02
    allow_growth_above_k: bool = False      # SE02 subcase
    free_reserve_deposit: bool = False      # SE04
    double_subtract_draw: bool = False      # SE04 subcase
    ignore_reserve_cap: bool = False        # SE04 subcase
    clamp_stock_to_floor: bool = False      # SE07
    ignore_consumption: bool = False        # SE07 subcase


@dataclass(frozen=True)
class EcosystemState:
    """Physical state of live stock S and separate harvested commons reserve B."""
    stock: Fraction
    reserve: Fraction
    carrying_capacity: Fraction
    floor: Fraction
    reserve_cap: Fraction

    def __post_init__(self) -> None:
        if self.carrying_capacity <= 0:
            raise ValueError("carrying_capacity must be positive")
        if self.floor < 0 or self.floor > self.carrying_capacity:
            raise ValueError("floor must satisfy 0 <= floor <= carrying_capacity")
        if self.reserve_cap < 0:
            raise ValueError("reserve_cap must be non-negative")
        if self.stock < 0 or self.stock > self.carrying_capacity:
            raise ValueError("stock must satisfy 0 <= stock <= carrying_capacity")
        if self.reserve < 0 or self.reserve > self.reserve_cap:
            raise ValueError("reserve must satisfy 0 <= reserve <= reserve_cap")


@dataclass(frozen=True)
class EcologicalStepResult:
    """Complete physical accounting record for one ecological step."""
    opening_stock: Fraction
    opening_reserve: Fraction
    delivered_consumption: Fraction
    reserve_draw: Fraction
    reserve_deposit: Fraction
    extraction: Fraction
    post_extraction_stock: Fraction
    growth: Fraction
    requested_shock: Fraction
    realized_shock: Fraction
    overflow: Fraction
    unavailable_loss: Fraction
    closing_stock: Fraction
    closing_reserve: Fraction
    external_floor_breach: bool

    def conservation_holds(self) -> bool:
        """Check S_next + B_next == S + B - U + G(X) + Q_realized."""
        lhs = self.closing_stock + self.closing_reserve
        rhs = (
            self.opening_stock
            + self.opening_reserve
            - self.delivered_consumption
            + self.growth
            + self.realized_shock
        )
        return (
            lhs == rhs
            and self.extraction == self.delivered_consumption - self.reserve_draw + self.reserve_deposit
            and self.post_extraction_stock == self.opening_stock - self.extraction
            and self.closing_stock == self.post_extraction_stock + self.growth + self.realized_shock
            and self.closing_reserve == self.opening_reserve + self.reserve_deposit - self.reserve_draw
        )


def piecewise_logistic_growth(
    stock: Fraction,
    carrying_capacity: Fraction,
    faults: EcologyFaultConfig = EcologyFaultConfig(),
) -> Fraction:
    """5-knot piecewise-linear logistic interpolant matching r=1/4 at 0, K/4, K/2, 3K/4, K.

    G(x) = min(3x/16, K/16 - |x - K/2|/16, 3(K - x)/16)
    Exact Fraction arithmetic avoids quadratic denominator blow-up while preserving
    exact non-binary rationals (e.g., for K=120: G(63)=117/16, G(1/3)=1/16, G(1/7)=3/112).
    """
    if carrying_capacity <= 0:
        raise ValueError("carrying_capacity must be positive")
    if stock < 0 or stock > carrying_capacity:
        raise ValueError("stock must satisfy 0 <= stock <= carrying_capacity")
    if stock == 0 or stock == carrying_capacity:
        if faults.allow_growth_above_k and stock == carrying_capacity:
            return Fraction(1, 1)
        return Fraction(0)

    if faults.use_float_growth:
        xf = float(stock)
        kf = float(carrying_capacity)
        gf = min(3.0 * xf / 16.0, kf / 16.0 - abs(xf - kf / 2.0) / 16.0, 3.0 * (kf - xf) / 16.0)
        return Fraction(gf)

    g = min(
        Fraction(3, 16) * stock,
        carrying_capacity / 16 - abs(stock - carrying_capacity / 2) / 16,
        Fraction(3, 16) * (carrying_capacity - stock),
    )
    if faults.allow_growth_above_k:
        return carrying_capacity - stock + Fraction(1, 1)
    return g


def apply_ecological_step(
    state: EcosystemState,
    delivered_consumption: Fraction,
    reserve_draw: Fraction = Fraction(0),
    reserve_deposit: Fraction = Fraction(0),
    requested_shock: Fraction = Fraction(0),
    faults: EcologyFaultConfig = EcologyFaultConfig(),
) -> tuple[EcosystemState, EcologicalStepResult]:
    """Execute one exact-Fraction physical step with separate harvested reserve B.

    Physical identities:
        E = U - D + J
        X = S - E
        S_next = X + G(X) + Q_realized   (bounded strictly to [0, K])
        B_next = B + J - D
        S_next + B_next = S + B - U + G(X) + Q_realized
    """
    u = Fraction(delivered_consumption)
    d = Fraction(reserve_draw)
    j = Fraction(reserve_deposit)
    q_req = Fraction(requested_shock)

    if u < 0 or d < 0 or j < 0:
        raise ValueError("consumption, draw, and deposit must be non-negative")
    if d > 0 and j > 0:
        raise ValueError("simultaneous reserve draw and deposit are disallowed")
    if d > state.reserve:
        raise ValueError(f"reserve draw {d} exceeds available reserve {state.reserve}")
    if d > u:
        raise ValueError(f"reserve draw {d} cannot exceed delivered consumption {u}")

    if faults.double_subtract_draw:
        b_next = state.reserve + j - 2 * d
    else:
        b_next = state.reserve + j - d

    if not faults.ignore_reserve_cap and (b_next < 0 or b_next > state.reserve_cap):
        raise ValueError(f"closing reserve {b_next} outside [0, {state.reserve_cap}]")

    if faults.ignore_consumption:
        e = Fraction(0)
    elif faults.free_reserve_deposit:
        e = u - d
    else:
        e = u - d + j

    if e < 0:
        raise ValueError(f"physical extraction {e} cannot be negative")
    if e > state.stock:
        raise ValueError(f"physical extraction {e} exceeds opening live stock {state.stock}")

    x = state.stock - e
    if faults.clamp_stock_to_floor and x < state.floor:
        x = state.floor

    g = piecewise_logistic_growth(x, state.carrying_capacity, faults=faults)
    s_pre = x + g
    s_raw = s_pre + q_req

    if s_raw < 0:
        s_next = Fraction(0)
        unavailable_loss = -s_raw
        overflow = Fraction(0)
        q_realized = -s_pre
    elif s_raw > state.carrying_capacity and not faults.allow_growth_above_k:
        s_next = state.carrying_capacity
        overflow = s_raw - state.carrying_capacity
        unavailable_loss = Fraction(0)
        q_realized = state.carrying_capacity - s_pre
    else:
        s_next = s_raw
        overflow = Fraction(0)
        unavailable_loss = Fraction(0)
        q_realized = q_req

    if faults.clamp_stock_to_floor and s_next < state.floor:
        s_next = state.floor

    external_floor_breach = s_next < state.floor

    next_state = EcosystemState(
        stock=min(state.carrying_capacity, max(Fraction(0), s_next)) if not faults.allow_growth_above_k else state.carrying_capacity,
        reserve=max(Fraction(0), min(state.reserve_cap, b_next)) if not faults.ignore_reserve_cap else b_next,
        carrying_capacity=state.carrying_capacity,
        floor=state.floor,
        reserve_cap=state.reserve_cap,
    ) if not (faults.allow_growth_above_k or faults.ignore_reserve_cap or faults.double_subtract_draw) else EcosystemState(
        stock=state.stock,
        reserve=state.reserve,
        carrying_capacity=state.carrying_capacity,
        floor=state.floor,
        reserve_cap=state.reserve_cap,
    )

    result = EcologicalStepResult(
        opening_stock=state.stock,
        opening_reserve=state.reserve,
        delivered_consumption=u,
        reserve_draw=d,
        reserve_deposit=j,
        extraction=e,
        post_extraction_stock=x,
        growth=g,
        requested_shock=q_req,
        realized_shock=q_realized,
        overflow=overflow,
        unavailable_loss=unavailable_loss,
        closing_stock=s_next,
        closing_reserve=b_next,
        external_floor_breach=external_floor_breach,
    )
    return next_state, result
