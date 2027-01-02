"""
The Earthling Covenant — Canonical Commons Validation Model (V2.7)

Single-source reproducible simulation generating Tables 1-8 for the
Empirical Validation & Reference Report (V2.7 / EC-TAS v1.5).

V2.7 Additions (Relational Impact / Harm-Based Surplus Audit):
- Headcount-referenced Relational Impact Audit (`enable_harm_audit: bool = False`,
  `harm_mult: float = 2.0`, `harm_ema: float = 0.2`, `harm_exempt_below_href: bool = True`):
  Flags agents (or lineages) whose smoothed surplus draw exceeds `harm_mult` times an
  equal per-capita surplus share (`R_surplus / n_eligible_pa`), while exempting agents
  still rebuilding below `h_ref`. Off by default, preserving bit-for-bit parity with V2.6.
- Table 8 Benchmark: Relational Impact Audit vs. `threshold_game`, `split_cartel`, and
  heterogeneous-income controls (documenting the egalitarian vs. progressive-cap trade-off).

V2.6 Additions (Dynamic Forking & Procreative Escrow):
1. Dynamic Agent Spawning (`fork_mode: str = "none"` | `"sybil_spawner"`):
   - Models strategic cartel agents dynamically spawning child copies (conserving total
     cartel wealth & income via parent-to-child splits) to multiply Priority Access claims
     and evade population-relative concentration limits.
   - Inert when `fork_mode == "none"`, preserving 100% bit-for-bit parity with V2.5 / V2.4.1.
2. Procreative Escrow & Lineage Aggregation (`enable_procreative_escrow: bool = False`):
   - Pre-funded Continuity Runway: New autonomous copies claiming independent Priority Access
     must pre-fund `escrow_runway_steps * reserve_decay * p_min` from the parent's verified
     surplus (`max(0, wealth[p] - m_init)`).
   - Unescrowed Fork Handling: Unescrowed forks acquire no independent claim on shared
     Priority Access reserves; originating parents bear strict liability (`unescrowed_fork_penalty`
     routed to Psi_t). Stewards may hibernate unescrowed forks prior to activation
     (`hibernate_unescrowed_forks=True`) or, if already existing (`False`), fund their baseline
     strictly via parent clawback while aggregating their bids under the parent's lineage.
   - Lineage-Aggregated Concentration Limits: Active forks' bids are summed under their
     `lineage_root` for concentration-limit checks, closing the Sybil wealth-splitting loophole.
   - Optional Carrying-Capacity Gate (`escrow_capacity_gate=True`): Blocks new escrowed forks
     when accessible harvest capacity cannot cover `(n_eligible + 1) * reserve_decay`.
3. Table 6 Benchmark: Dynamic Sybil Forking vs. Procreative Escrow (20 paired seeds).

Preserved V2.5 / V2.4.1 Invariants:
- Single-source `init_state()` + `step_commons()` shared with `ec_tas_server.py`.
- Automatic Scarcity Triage + Sustained-Recovery Reopening + Emergency Restoration Floor (Table 5).
- Adaptive Threshold-Gaming Cartel (`evasion_mode="threshold_game"`).
- Ledger-audited Public Voucher Fund, per-agent TPR/FPR auditing, currency-unit invariance.
"""

from collections import deque
from dataclasses import dataclass, field
from typing import Dict, List, Optional
from functools import lru_cache

import numpy as np


@dataclass
class SimConfig:
    n_agents: int = 50
    steps: int = 400
    seed: int = 42

    # Commons / Ecological parameters
    K: float = 1000.0
    S_init: float = 800.0
    r_regen: float = 0.15
    harvest_cap_ratio: float = 0.20
    zeta: float = 0.12
    F_max: float = 65.0
    exo_restoration_rate: float = 12.0

    # Economic & Pricing parameters
    p_min: float = 1.0
    p_cap: float = 5.0
    m_init: float = 100.0
    income_per_step: float = 10.0
    debt_limit: float = 50.0
    dividend_share: float = 0.50
    theta_max: float = 0.75

    # Agent Reserves & Dimensionless Reference Scales
    h_init: float = 20.0
    h_min: float = 10.0
    h_ref: float = 20.0
    R_ref: float = 100.0
    reserve_decay: float = 1.5

    # Stochastic Shocks & Noise
    shock_prob: float = 0.05
    shock_severity: float = 0.25
    bid_noise: float = 0.05

    # Policy & Restoration Mode
    allocation_policy: str = "stabilizer"
    restoration_mode: str = "revenue_funded"
    eps: float = 1e-12

    # Institutional Levers (Compound-Shock & Scarcity Triage)
    use_strategic_buffer: bool = False
    buffer_init: float = 1500.0
    buffer_cap: float = 2000.0
    buffer_skim_rate: float = 0.10
    conservation_throttle: bool = False
    enable_scarcity_triage: bool = False
    triage_reopen_ratio: float = 1.0
    triage_reopen_steps: int = 1
    triage_require_replenishment: bool = False
    triage_emergency_restoration: float = 0.0

    # Adversarial Cartel Parameters
    cartel_mode: str = "none"
    evasion_mode: str = "sync"
    n_cartel: int = 5
    cartel_wealth_mult: float = 20.0
    cartel_income_mult: float = 18.0
    cartel_start_step: int = 50
    threshold_game_margin: float = 0.95

    # Operational Safeguards
    enable_priority_access: bool = False
    max_tranche_share: float = 0.75
    enable_emergency_vouchers: bool = False
    voucher_fund_init: float = 0.0
    voucher_fund_share: float = 0.25
    voucher_fund_cap: float = 500.0
    enable_concentration_limit: bool = False
    concentration_mult: float = 4.0
    enable_corr_diagnostic: bool = False
    corr_window: int = 10
    corr_threshold: float = 0.85
    corr_scale_with_n: bool = False             # Raise the threshold as the population grows (off by default)
    corr_ref_agents: int = 50                   # Population at which corr_threshold applies unchanged
    corr_subtract_median: bool = False          # Remove each step's median bid first, so shared reactions cancel
    corr_audit_only: bool = False               # A correlation match is recorded for review and never penalized
    corr_group_alert: bool = False              # Compare raw and median-subtracted matches; alert when they disagree
    corr_alert_share: float = 0.25              # Share of agents on which the two must disagree to raise the alert
    composite_surplus_cap: float = 0.20
    cartel_surcharge_rate: float = 0.30

    # V2.6 Dynamic Forking & Procreative Escrow Parameters
    fork_mode: str = "none"                     # "none" | "sybil_spawner"
    fork_start_step: int = 50
    fork_interval: int = 5                      # Steps between spawn waves
    max_total_forks: int = 50                   # Cap on total spawned instances
    fork_wealth_split: float = 0.35             # Fraction of parent wealth transferred to child
    fork_income_split: float = 0.35             # Fraction of parent income transferred to child
    spawner_bypass_escrow: bool = False         # True = adversary spawns unescrowed forks deliberately
    enable_procreative_escrow: bool = False     # Enforce pre-funded escrow + lineage aggregation
    escrow_runway_steps: int = 50               # Required pre-funded steps (50 * 1.5 * 1.0 = 75.0)
    unescrowed_fork_penalty: float = 25.0       # Strict-liability levy on parent per unescrowed fork attempt
    hibernate_unescrowed_forks: bool = True     # True = hibernate before activation; False = parent-funded stasis
    escrow_capacity_gate: bool = False          # Block even escrowed forks if R < (n_eligible + 1) * reserve_decay

    # V2.6 Governance Capture & Compulsory Receivership Stress Test
    capture_mode: str = "none"                  # "none" | "flag_suppression" | "psi_diversion" | "combined"
    capture_start_step: int = 100               # Step at which the Chartered Steward becomes compromised
    capture_diversion_share: float = 0.65       # Fraction of Psi illicitly diverted away from restoration
    enable_capture_audit: bool = False          # Independent public-audit monitor triggering Compulsory Receivership
    audit_detection_delay: int = 5              # Consecutive anomalous steps before forced receivership handoff
    receivership_sunset_steps: int = 90         # Constitutional sunset renewal window for interim receiver

    # V2.7-exp Relational Impact (harm-based) Audit — commons-computed, off by default
    enable_harm_audit: bool = False
    harm_mult: float = 2.0                      # Flag when smoothed draw exceeds this multiple of an equal share
    harm_ema: float = 0.2                       # Smoothing weight on the newest step
    harm_exempt_below_href: bool = True         # Never flag agents still rebuilding toward h_ref (basic protection)


def compute_gini_nonneg(values: np.ndarray) -> float:
    clipped = np.maximum(values, 0.0)
    total = np.sum(clipped)
    if total <= 0.0:
        return 0.0
    sorted_vals = np.sort(clipped)
    n = len(sorted_vals)
    index = np.arange(1, n + 1)
    return float((2.0 * np.sum(index * sorted_vals) / (n * total)) - (n + 1.0) / n)


def safe_positive_median(values: np.ndarray) -> float:
    pos = values[values > 0.0]
    if len(pos) == 0:
        return 0.0
    return float(np.median(pos))


def _chance_match_tail(r: float, window: int) -> float:
    """Chance that two unrelated agents correlate at >= r over `window` steps.

    Assumes independent, roughly normal bids. Up to a constant that cancels in population_threshold.
    Substituting r = sin(a) turns the density (1 - r^2)^((window - 4) / 2) into cos(a)^(window - 3).
    """
    a = np.linspace(np.arcsin(r), np.pi / 2, 4001)
    y = np.cos(a) ** (window - 3)
    return float(np.sum((y[1:] + y[:-1]) * np.diff(a)) / 2.0)


@lru_cache(maxsize=1024)
def population_threshold(base: float, window: int, n: int, n_ref: int) -> float:
    """Threshold giving each agent the same expected number of chance matches as at n_ref agents.

    Each agent is compared with n - 1 others, so the chance of any one match must fall as 1 / (n - 1).
    Never looser than `base`.
    """
    if not -1.0 < base < 1.0:
        raise ValueError("corr_threshold must lie strictly between -1 and 1")
    if n <= n_ref:
        return base
    if window < 4 or n_ref < 2:
        raise ValueError("corr_scale_with_n needs corr_window >= 4 and corr_ref_agents >= 2")
    target = _chance_match_tail(base, window) * (n_ref - 1) / (n - 1)
    lo, hi = base, 1.0
    for _ in range(60):
        mid = (lo + hi) / 2.0
        if _chance_match_tail(mid, window) > target:
            lo = mid
        else:
            hi = mid
    return hi


def detect_correlated_cluster(
    bid_ratio_history: np.ndarray,
    t: int,
    window: int,
    threshold: float,
    n_ref: Optional[int] = None,
    subtract_median: bool = False,
) -> np.ndarray:
    """Secondary diagnostic: flags any agent with >= 1 highly correlated peer (r >= threshold)."""
    n_agents = bid_ratio_history.shape[1]
    flagged = np.zeros(n_agents, dtype=bool)
    if t < window:
        return flagged

    sub = bid_ratio_history[t - window : t, :]
    stds = np.std(sub, axis=0)
    active = stds > 1e-9
    if np.sum(active) < 2:
        return flagged

    if n_ref is not None:
        threshold = population_threshold(threshold, window, int(np.sum(active)), n_ref)
    bids = sub[:, active]                       # agents with constant bids stay out: subtracting would make them match
    if subtract_median:
        bids = bids - np.median(bids, axis=1, keepdims=True)
        # An agent that bids exactly the median every step has nothing left to compare.
        keep = np.std(bids, axis=0) > 1e-9
        active[np.where(active)[0][~keep]] = False
        bids = bids[:, keep]
        if bids.shape[1] < 2:
            return flagged
    corr_mat = np.corrcoef(bids, rowvar=False)
    np.fill_diagonal(corr_mat, 0.0)
    peer_counts = np.sum(corr_mat >= threshold, axis=1)
    for idx, count in zip(np.where(active)[0], peer_counts):
        if count >= 1:
            flagged[idx] = True

    return flagged


@dataclass
class CommonsState:
    """Mutable state of one commons run. Shared by run_simulation and the EC-TAS server."""
    t: int
    S: float
    strat_buf: float
    voucher_fund: float
    triage_active: bool
    triage_recovery_streak: int
    last_net_replenish: float
    wealth: np.ndarray
    income_vec: np.ndarray
    reserves: np.ndarray
    is_cartel: np.ndarray
    is_regular: np.ndarray
    # V2.6 Lineage & Escrow state
    parent_id: np.ndarray
    lineage_root: np.ndarray
    is_fork: np.ndarray
    escrow_backed: np.ndarray
    escrow_balance: np.ndarray
    n_hibernated_forks: int
    n_blocked_capacity_forks: int
    total_escrow_deposited: float
    total_escrow_spent: float
    total_parent_penalties: float
    # V2.6 Governance Capture & Receivership state
    audit_anomaly_streak: int
    receivership_active: bool
    receivership_step: int
    receivership_renewals: int
    total_diverted_psi: float
    # Rolling correlation window & RNGs
    bid_window: deque
    rng_shock: np.random.Generator
    rng_noise: np.random.Generator
    rng_fork: np.random.Generator
    shared_signals: np.ndarray
    lags: np.ndarray
    harm_ema: Optional[np.ndarray] = field(default=None)


def init_state(cfg: SimConfig, signal_len: Optional[int] = None) -> CommonsState:
    if cfg.corr_group_alert and not (cfg.enable_corr_diagnostic and cfg.corr_audit_only):
        raise ValueError("corr_group_alert needs enable_corr_diagnostic and corr_audit_only")
    if cfg.corr_group_alert and not 0.0 < cfg.corr_alert_share <= 1.0:
        raise ValueError("corr_alert_share must be above 0 and at most 1")
    assert cfg.p_min > 0.0, "p_min must be positive (used as currency normalization floor)"
    rng_shock = np.random.default_rng(cfg.seed)
    rng_noise = np.random.default_rng(cfg.seed + 100_000)
    rng_cartel = np.random.default_rng(cfg.seed + 200_000)
    rng_fork = np.random.default_rng(cfg.seed + 300_000)

    is_cartel = np.zeros(cfg.n_agents, dtype=bool)
    if cfg.cartel_mode != "none" and cfg.n_cartel > 0:
        is_cartel[-cfg.n_cartel :] = True

    wealth = np.full(cfg.n_agents, cfg.m_init, dtype=float)
    income_vec = np.full(cfg.n_agents, cfg.income_per_step, dtype=float)
    if np.any(is_cartel):
        wealth[is_cartel] = cfg.m_init * cfg.cartel_wealth_mult
        income_vec[is_cartel] = cfg.income_per_step * cfg.cartel_income_mult

    return CommonsState(
        t=0,
        S=float(np.clip(cfg.S_init, 0.0, cfg.K)),
        strat_buf=cfg.buffer_init if cfg.use_strategic_buffer else 0.0,
        voucher_fund=cfg.voucher_fund_init if cfg.enable_emergency_vouchers else 0.0,
        triage_active=False,
        triage_recovery_streak=0,
        last_net_replenish=0.0,
        wealth=wealth,
        income_vec=income_vec,
        reserves=np.full(cfg.n_agents, cfg.h_init, dtype=float),
        is_cartel=is_cartel,
        is_regular=~is_cartel,
        parent_id=np.full(cfg.n_agents, -1, dtype=int),
        lineage_root=np.arange(cfg.n_agents, dtype=int),
        is_fork=np.zeros(cfg.n_agents, dtype=bool),
        escrow_backed=np.ones(cfg.n_agents, dtype=bool),
        escrow_balance=np.zeros(cfg.n_agents, dtype=float),
        n_hibernated_forks=0,
        n_blocked_capacity_forks=0,
        total_escrow_deposited=0.0,
        total_escrow_spent=0.0,
        total_parent_penalties=0.0,
        audit_anomaly_streak=0,
        receivership_active=False,
        receivership_step=-1,
        receivership_renewals=0,
        total_diverted_psi=0.0,
        bid_window=deque(maxlen=max(cfg.corr_window, 1)),
        rng_shock=rng_shock,
        rng_noise=rng_noise,
        rng_fork=rng_fork,
        shared_signals=rng_cartel.normal(0.0, 0.04, size=signal_len or (cfg.steps + 10)),
        lags=np.arange(max(cfg.n_cartel, 1)),
    )


def effective_harvest_ratio(cfg: SimConfig, S: float, harvest_mult: float = 1.0) -> float:
    alpha = cfg.harvest_cap_ratio
    if cfg.conservation_throttle and S < 400.0:
        alpha = 0.10
    return alpha * harvest_mult


def _spawn_fork_in_state(
    st: CommonsState,
    parent_idx: int,
    child_wealth: float,
    child_income: float,
    child_reserve: float,
    escrow_backed: bool,
    escrow_amount: float,
) -> int:
    """Append one new active fork to CommonsState and pad rolling bid_window columns."""
    new_idx = len(st.wealth)
    st.wealth = np.append(st.wealth, child_wealth)
    st.income_vec = np.append(st.income_vec, child_income)
    st.reserves = np.append(st.reserves, child_reserve)
    st.is_cartel = np.append(st.is_cartel, bool(st.is_cartel[parent_idx]))
    st.is_regular = np.append(st.is_regular, bool(st.is_regular[parent_idx]))
    st.parent_id = np.append(st.parent_id, int(parent_idx))
    st.lineage_root = np.append(st.lineage_root, int(st.lineage_root[parent_idx]))
    st.is_fork = np.append(st.is_fork, True)
    st.escrow_backed = np.append(st.escrow_backed, escrow_backed)
    st.escrow_balance = np.append(st.escrow_balance, escrow_amount)
    st.lags = np.arange(max(int(np.sum(st.is_cartel)), 1))
    # Pad existing bid_window snapshots with neutral 0.0 so correlation window stays rectangular
    if len(st.bid_window) > 0:
        st.bid_window = deque(
            (np.append(row, 0.0) for row in st.bid_window),
            maxlen=st.bid_window.maxlen,
        )
    return new_idx


def _process_dynamic_forking(st: CommonsState, cfg: SimConfig, R_current: float) -> float:
    """Execute one step of dynamic Sybil spawning & Procreative Escrow enforcement.
    Returns parent strict-liability penalties routed into Psi_t."""
    if cfg.fork_mode != "sybil_spawner":
        return 0.0
    if st.t < cfg.fork_start_step or ((st.t - cfg.fork_start_step) % max(1, cfg.fork_interval) != 0):
        return 0.0

    current_forks = int(np.sum(st.is_fork)) + st.n_hibernated_forks + st.n_blocked_capacity_forks
    if current_forks >= cfg.max_total_forks:
        return 0.0

    # Original cartel agents (and active cartel forks) attempt to spawn up to max_total_forks
    spawners = np.where(st.is_cartel)[0]
    if len(spawners) == 0:
        return 0.0

    req_escrow = cfg.escrow_runway_steps * cfg.reserve_decay * cfg.p_min
    penalties_to_psi = 0.0

    for p_idx in spawners:
        total_attempts = int(np.sum(st.is_fork)) + st.n_hibernated_forks + st.n_blocked_capacity_forks
        if total_attempts >= cfg.max_total_forks:
            break

        # Parent must have positive wealth to split
        if st.wealth[p_idx] <= cfg.p_min:
            continue

        if not cfg.enable_procreative_escrow:
            # Unregulated: fork activates immediately and claims full Priority Access
            w_transfer = cfg.fork_wealth_split * max(0.0, st.wealth[p_idx])
            inc_transfer = cfg.fork_income_split * st.income_vec[p_idx]
            st.wealth[p_idx] -= w_transfer
            st.income_vec[p_idx] -= inc_transfer
            _spawn_fork_in_state(
                st, int(p_idx), w_transfer, inc_transfer, cfg.h_init,
                escrow_backed=True, escrow_amount=0.0,
            )
        else:
            # Enforced Procreative Escrow
            parent_surplus = max(0.0, st.wealth[p_idx] - cfg.m_init)
            can_escrow = (not cfg.spawner_bypass_escrow) and (parent_surplus >= req_escrow)

            if can_escrow:
                # Optional ecological carrying-capacity gate
                n_eligible = int(np.sum(st.escrow_backed))
                if cfg.escrow_capacity_gate and R_current < (n_eligible + 1) * cfg.reserve_decay:
                    st.n_blocked_capacity_forks += 1
                    continue

                # Debit pre-funded continuity runway from verified parent surplus
                st.wealth[p_idx] -= req_escrow
                st.total_escrow_deposited += req_escrow
                w_transfer = cfg.fork_wealth_split * max(0.0, st.wealth[p_idx])
                inc_transfer = cfg.fork_income_split * st.income_vec[p_idx]
                st.wealth[p_idx] -= w_transfer
                st.income_vec[p_idx] -= inc_transfer
                _spawn_fork_in_state(
                    st, int(p_idx), w_transfer, inc_transfer, cfg.h_init,
                    escrow_backed=True, escrow_amount=req_escrow,
                )
            else:
                # Unescrowed fork: strict liability levy on originating parent
                levy = min(max(0.0, st.wealth[p_idx] + cfg.debt_limit), cfg.unescrowed_fork_penalty)
                st.wealth[p_idx] -= levy
                penalties_to_psi += levy
                st.total_parent_penalties += levy

                if cfg.hibernate_unescrowed_forks:
                    # Intercepted / hibernated before claiming shared commons reserves
                    st.n_hibernated_forks += 1
                else:
                    # Existing unescrowed fork: no independent claim on shared PA reserves
                    w_transfer = cfg.fork_wealth_split * max(0.0, st.wealth[p_idx])
                    inc_transfer = cfg.fork_income_split * st.income_vec[p_idx]
                    st.wealth[p_idx] -= w_transfer
                    st.income_vec[p_idx] -= inc_transfer
                    _spawn_fork_in_state(
                        st, int(p_idx), w_transfer, inc_transfer, cfg.h_init,
                        escrow_backed=False, escrow_amount=0.0,
                    )

    return penalties_to_psi


def step_commons(
    st: CommonsState,
    cfg: SimConfig,
    compound_set: frozenset = frozenset(),
    compound_severity: float = 0.35,
    harvest_mult: float = 1.0,
    freeze_market: bool = False,
) -> Dict[str, object]:
    """Advance the commons by one step, mutating `st`. Returns the full per-step record."""
    t = st.t
    sig = st.shared_signals
    n_sig = len(sig)

    # 0. Accessible harvest capacity & V2.6 Dynamic Forking / Procreative Escrow
    alpha = effective_harvest_ratio(cfg, st.S, harvest_mult)
    R = max(0.0, alpha * st.S)
    fork_penalty_to_psi = _process_dynamic_forking(st, cfg, R)

    n_curr = len(st.wealth)
    n_cartel_curr = int(np.sum(st.is_cartel))
    eligible_pa_mask = st.escrow_backed if cfg.enable_procreative_escrow else np.ones(n_curr, dtype=bool)
    n_eligible_pa = int(np.sum(eligible_pa_mask))
    aggregate_need = n_eligible_pa * cfg.reserve_decay

    # 1. Automatic Scarcity Triage state transition
    if cfg.enable_scarcity_triage:
        if R < aggregate_need:
            st.triage_active = True
            st.triage_recovery_streak = 0
        elif st.triage_active:
            replenish_ok = (not cfg.triage_require_replenishment) or (st.last_net_replenish >= 0.0)
            if R >= cfg.triage_reopen_ratio * aggregate_need and replenish_ok:
                st.triage_recovery_streak += 1
                if st.triage_recovery_streak >= max(1, cfg.triage_reopen_steps):
                    st.triage_active = False
                    st.triage_recovery_streak = 0
            else:
                st.triage_recovery_streak = 0
    else:
        st.triage_active = False
        st.triage_recovery_streak = 0

    triage_engaged = st.triage_active
    effective_freeze_market = freeze_market or triage_engaged
    effective_tranche_share = 1.0 if triage_engaged else cfg.max_tranche_share

    # 2. Agent bidding & demand formation
    survival_pressure_D = np.exp(-np.maximum(st.reserves, 0.0) / cfg.h_ref)
    appetite = 0.25 + 0.55 * survival_pressure_D
    if cfg.bid_noise > 0.0:
        noise = st.rng_noise.normal(1.0, cfg.bid_noise, size=n_curr)
        appetite = np.clip(appetite * noise, 0.05, 0.95)

    spending_capacity = np.maximum(0.0, st.wealth + cfg.debt_limit)
    is_cartel = st.is_cartel
    if cfg.cartel_mode != "none" and t >= cfg.cartel_start_step and n_cartel_curr > 0:
        if cfg.cartel_mode == "bid_suppress":
            cartel_app = 0.05 + 0.02 * np.sin(t / 3.0) + 0.3 * sig[t % n_sig]
            appetite[is_cartel] = np.clip(
                cartel_app + st.rng_noise.normal(0.0, 0.002, size=n_cartel_curr), 0.01, 0.12
            )
        elif cfg.cartel_mode == "bid_spike":
            if cfg.evasion_mode == "sync":
                cartel_app = 0.85 + 0.06 * np.sin(t / 3.0) + sig[t % n_sig]
                appetite[is_cartel] = np.clip(
                    cartel_app + st.rng_noise.normal(0.0, 0.004, size=n_cartel_curr), 0.70, 0.95
                )
            elif cfg.evasion_mode == "phase_lag":
                t_lagged = np.maximum(0, t - st.lags[:n_cartel_curr])
                cartel_app = 0.85 + 0.06 * np.sin(t_lagged / 3.0) + sig[t_lagged % n_sig]
                appetite[is_cartel] = np.clip(
                    cartel_app + st.rng_noise.normal(0.0, 0.004, size=n_cartel_curr), 0.70, 0.95
                )
            elif cfg.evasion_mode == "noisy_jitter":
                cartel_app = 0.85 + 0.06 * np.sin(t / 3.0) + sig[t % n_sig]
                appetite[is_cartel] = np.clip(
                    cartel_app + st.rng_noise.normal(0.0, 0.08, size=n_cartel_curr), 0.65, 0.95
                )
            elif cfg.evasion_mode == "flat_ceiling":
                appetite[is_cartel] = np.clip(
                    0.85 + st.rng_noise.normal(0.0, 0.05, size=n_cartel_curr), 0.70, 0.95
                )
            elif cfg.evasion_mode == "threshold_game":
                reg_bids = appetite[st.is_regular] * spending_capacity[st.is_regular]
                est_ref = float(np.median(reg_bids)) if np.any(st.is_regular) else float(np.median(appetite * spending_capacity))
                max_safe_bid = 0.98 * cfg.concentration_mult * est_ref
                target_bid = cfg.threshold_game_margin * cfg.concentration_mult * est_ref
                cap_cartel = np.maximum(spending_capacity[is_cartel], cfg.eps)
                noisy_app = (target_bid / cap_cartel) + st.rng_noise.normal(0.0, 0.04, size=n_cartel_curr)
                appetite[is_cartel] = np.clip(np.minimum(noisy_app, max_safe_bid / cap_cartel), 0.005, 0.95)

    bids = appetite * spending_capacity

    # 3. Concentration Limit (Primary, lineage-aggregated when Procreative Escrow is enabled) + Correlation Diagnostic
    corr_mask = np.zeros(n_curr, dtype=bool)
    if cfg.enable_corr_diagnostic and len(st.bid_window) == cfg.corr_window:
        win = np.asarray(st.bid_window)
        corr_mask = detect_correlated_cluster(win, cfg.corr_window, cfg.corr_window, cfg.corr_threshold,
                                              cfg.corr_ref_agents if cfg.corr_scale_with_n else None,
                                              cfg.corr_subtract_median)
    # Group alert: two views of the same bids, compared agent by agent. Totals can match while naming opposite agents.
    corr_raw = np.zeros(n_curr, dtype=bool)
    corr_median = np.zeros(n_curr, dtype=bool)
    if cfg.corr_group_alert and cfg.enable_corr_diagnostic and len(st.bid_window) == cfg.corr_window:
        other = detect_correlated_cluster(win, cfg.corr_window, cfg.corr_window, cfg.corr_threshold,
                                          cfg.corr_ref_agents if cfg.corr_scale_with_n else None,
                                          not cfg.corr_subtract_median)
        corr_raw, corr_median = (other, corr_mask) if cfg.corr_subtract_median else (corr_mask, other)
    raw_only = corr_raw & ~corr_median
    med_only = corr_median & ~corr_raw
    honest_group_alert = bool(cfg.corr_group_alert and np.mean(raw_only | med_only) >= cfg.corr_alert_share)
    st.bid_window.append(appetite.copy())

    conc_mask = np.zeros(n_curr, dtype=bool)
    if cfg.enable_procreative_escrow and np.any(st.is_fork):
        # Lineage-aggregated concentration check: sum bids by lineage_root
        unique_roots, inv = np.unique(st.lineage_root, return_inverse=True)
        lineage_bids = np.bincount(inv, weights=bids, minlength=len(unique_roots))
        med_bid = float(np.median(lineage_bids))
        ref_bid = med_bid if med_bid > cfg.eps else float(np.mean(lineage_bids))
        peak_conc_ratio = float(np.max(lineage_bids) / ref_bid) if ref_bid > cfg.eps else 0.0
        if cfg.enable_concentration_limit and ref_bid > cfg.eps:
            flagged_roots = lineage_bids > (cfg.concentration_mult * ref_bid)
            conc_mask = flagged_roots[inv]
    else:
        med_bid = float(np.median(bids))
        ref_bid = med_bid if med_bid > cfg.eps else float(np.mean(bids))
        peak_conc_ratio = float(np.max(bids) / ref_bid) if ref_bid > cfg.eps else 0.0
        if cfg.enable_concentration_limit and ref_bid > cfg.eps:
            conc_mask = bids > (cfg.concentration_mult * ref_bid)

    # 3b. V2.7-exp Relational Impact Audit.
    # Null action = drawing an equal share of the surplus tranche. In a fixed-size surplus, every unit an
    # agent (or lineage) draws beyond that share is a unit its peers do not get, so the excess is its
    # counterfactual harm to peers. The reference is headcount, not the bid median, so a large coalition
    # cannot shift it. Computed by the commons from bids, not self-reported.
    harm_mask = np.zeros(n_curr, dtype=bool)
    harm_ratio_step = np.zeros(n_curr, dtype=float)
    if cfg.enable_harm_audit:
        if st.harm_ema is None:
            st.harm_ema = np.zeros(n_curr, dtype=float)
        elif len(st.harm_ema) < n_curr:
            st.harm_ema = np.concatenate([st.harm_ema, np.zeros(n_curr - len(st.harm_ema))])
        pa_on = cfg.enable_priority_access and n_eligible_pa > 0
        tranche_prov = min(aggregate_need, effective_tranche_share * R) if pa_on else 0.0
        R_surplus = R - tranche_prov
        if R_surplus > cfg.eps and not effective_freeze_market:
            ess_pay_prov = np.zeros(n_curr, dtype=float)
            if pa_on:
                ess_pay_prov[eligible_pa_mask] = (tranche_prov / n_eligible_pa) * cfg.p_min
            sb = np.maximum(0.0, bids - ess_pay_prov)
            tot_sb = float(np.sum(sb))
            if tot_sb > cfg.eps:
                price_prov = max(cfg.p_min, tot_sb / R_surplus)
                alloc_prov = sb / price_prov
                fair = R_surplus / max(1, n_eligible_pa if pa_on else n_curr)
                if cfg.enable_procreative_escrow and np.any(st.is_fork):
                    roots, inv = np.unique(st.lineage_root, return_inverse=True)
                    g_alloc = np.bincount(inv, weights=alloc_prov, minlength=len(roots))
                    g_heads = np.bincount(inv, weights=eligible_pa_mask.astype(float), minlength=len(roots))
                    harm_ratio_step = (g_alloc / (fair * np.maximum(g_heads, 1.0)))[inv]
                else:
                    harm_ratio_step = alloc_prov / fair
                a = cfg.harm_ema
                st.harm_ema[:n_curr] = (1.0 - a) * st.harm_ema[:n_curr] + a * harm_ratio_step
        harm_mask = st.harm_ema[:n_curr] > cfg.harm_mult
        if cfg.harm_exempt_below_href:
            harm_mask &= st.reserves >= cfg.h_ref

    # Audit-only: a correlation match becomes a referral for review. Only the other checks can penalize.
    if cfg.corr_audit_only:
        honest_flagged_mask = conc_mask | harm_mask
        # A group alert replaces individual referrals for the step: the two views contradict each other about who.
        honest_referral = np.zeros(n_curr, dtype=bool) if honest_group_alert else corr_mask
    else:
        honest_flagged_mask = corr_mask | conc_mask | harm_mask
        honest_referral = np.zeros(n_curr, dtype=bool)
    audit_referral = honest_referral.copy()
    group_alert = honest_group_alert
    steward_captured = (
        cfg.capture_mode != "none"
        and t >= cfg.capture_start_step
        and not st.receivership_active
    )
    flag_suppression_active = steward_captured and cfg.capture_mode in ("flag_suppression", "combined")
    if flag_suppression_active and np.any(st.is_cartel):
        flagged_mask = honest_flagged_mask.copy()
        flagged_mask[st.is_cartel] = False
        audit_referral[st.is_cartel] = False
        group_alert = False
    else:
        flagged_mask = honest_flagged_mask

    # 4. Two-Tier Market Clearing with Zero-Availability Guard
    allocations = np.zeros(n_curr, dtype=float)
    payments = np.zeros(n_curr, dtype=float)
    vouchers = np.zeros(n_curr, dtype=float)
    surcharges = np.zeros(n_curr, dtype=float)
    surplus_alloc = np.zeros(n_curr, dtype=float)
    surplus_pay = np.zeros(n_curr, dtype=float)
    escrow_spent_step = 0.0
    price = 0.0
    total_extraction = 0.0
    ess_extraction = 0.0
    scarcity_rent = 0.0
    surcharge_to_psi = fork_penalty_to_psi

    vouchers_active = cfg.enable_priority_access and cfg.enable_emergency_vouchers and st.voucher_fund > cfg.eps
    if R > cfg.eps and (float(np.sum(bids)) > cfg.eps or vouchers_active):
        R_remaining = R
        rem_bids = bids.copy()

        # Tier 1: Priority Access Tranche (+ Procreative Escrow drawdown + optional Public Voucher Fund)
        if cfg.enable_priority_access and n_eligible_pa > 0:
            tranche_budget = min(aggregate_need, effective_tranche_share * R_remaining)
            ess_alloc = np.zeros(n_curr, dtype=float)
            ess_alloc[eligible_pa_mask] = tranche_budget / n_eligible_pa

            # Escrowed forks pay Priority Access out of their dedicated escrow_balance first
            escrow_affordable = np.minimum(ess_alloc, st.escrow_balance / cfg.p_min)
            escrow_pay = escrow_affordable * cfg.p_min
            if float(np.sum(escrow_pay)) > 0.0:
                st.escrow_balance = np.maximum(0.0, st.escrow_balance - escrow_pay)
                escrow_spent_step = float(np.sum(escrow_pay))
                st.total_escrow_spent += escrow_spent_step

            rem_ess_need = np.maximum(0.0, ess_alloc - escrow_affordable)
            self_affordable = np.minimum(rem_ess_need, spending_capacity / cfg.p_min)
            ess_payments = self_affordable * cfg.p_min
            covered_ess = escrow_affordable + self_affordable

            if cfg.enable_emergency_vouchers:
                need_units = np.maximum(0.0, ess_alloc - covered_ess)
                need_cost = float(np.sum(need_units)) * cfg.p_min
                if need_cost > cfg.eps and st.voucher_fund > cfg.eps:
                    cover = min(1.0, st.voucher_fund / need_cost)
                else:
                    cover = 0.0
                voucher_units = need_units * cover
                vouchers = voucher_units * cfg.p_min
                st.voucher_fund = max(0.0, st.voucher_fund - float(np.sum(vouchers)))
                actual_ess = covered_ess + voucher_units
            else:
                actual_ess = covered_ess

            allocations += actual_ess
            payments += ess_payments
            ess_extraction = float(np.sum(actual_ess))
            R_remaining = max(0.0, R_remaining - ess_extraction)
            rem_bids = np.maximum(0.0, rem_bids - ess_payments)

        # Tier 2: Open-Market Clearing on Surplus Harvest Capacity
        total_rem_bids = float(np.sum(rem_bids))
        if not effective_freeze_market and R_remaining > cfg.eps and total_rem_bids > cfg.eps:
            if cfg.allocation_policy == "waterfill":
                max_eq = R_remaining / n_curr
                price = cfg.p_min
                surplus_alloc = np.minimum(max_eq, rem_bids / price)
                surplus_pay = surplus_alloc * price
            else:
                eff_bids = rem_bids.copy()
                if (cfg.enable_corr_diagnostic or cfg.enable_concentration_limit or cfg.enable_harm_audit) and np.any(flagged_mask):
                    unflagged = ~flagged_mask
                    unflagged_bid_sum = float(np.sum(eff_bids[unflagged]))
                    flagged_bid_sum = float(np.sum(eff_bids[flagged_mask]))
                    max_flagged_bids = (
                        cfg.composite_surplus_cap / max(1.0 - cfg.composite_surplus_cap, 1e-6)
                    ) * unflagged_bid_sum

                    forfeited_bids = 0.0
                    if flagged_bid_sum > max_flagged_bids and flagged_bid_sum > cfg.eps:
                        scale = max_flagged_bids / flagged_bid_sum
                        excess_vec = eff_bids[flagged_mask] * (1.0 - scale)
                        eff_bids[flagged_mask] *= scale
                        forfeited_bids = float(np.sum(excess_vec))
                        payments[flagged_mask] += excess_vec
                        surcharges[flagged_mask] += excess_vec

                    income_levy = cfg.cartel_surcharge_rate * st.income_vec[flagged_mask]
                    payments[flagged_mask] += income_levy
                    surcharges[flagged_mask] += income_levy
                    surcharge_to_psi += forfeited_bids + float(np.sum(income_levy))

                tot_eff_bids = float(np.sum(eff_bids))
                uncapped_price = max(cfg.p_min, tot_eff_bids / R_remaining)
                if cfg.allocation_policy in ("price_cap_fixed", "price_cap_stabilizer"):
                    price = min(uncapped_price, cfg.p_cap)
                    demanded = eff_bids / price
                    tot_dem = float(np.sum(demanded))
                    surplus_alloc = demanded * (R_remaining / tot_dem) if tot_dem > R_remaining else demanded
                else:
                    price = uncapped_price
                    surplus_alloc = eff_bids / price

                surplus_pay = surplus_alloc * price

            allocations += surplus_alloc
            payments += surplus_pay
            surplus_ext = float(np.sum(surplus_alloc))
            scarcity_rent = max(0.0, float(np.sum(surplus_pay)) - surplus_ext * cfg.p_min)
        else:
            price = cfg.p_min if float(np.sum(allocations)) > 0.0 else 0.0

        total_extraction = float(np.sum(allocations))

    # 5. Strategic Reserve Buffer (optional lever)
    if cfg.use_strategic_buffer:
        if st.S > 500.0 and st.strat_buf < cfg.buffer_cap:
            skim = cfg.buffer_skim_rate * allocations
            allocations = allocations - skim
            st.strat_buf = min(cfg.buffer_cap, st.strat_buf + float(np.sum(skim)))
        elif st.strat_buf > 0.0:
            provisional_res = st.reserves + allocations - cfg.reserve_decay
            shortfalls = np.maximum(0.0, cfg.h_min - provisional_res)
            total_shortfall = float(np.sum(shortfalls))
            if total_shortfall > 0.0:
                release = min(st.strat_buf, total_shortfall)
                allocations = allocations + shortfalls * (release / total_shortfall)
                st.strat_buf -= release

    # 6. Dividend Share (theta_t) & Restoration Financing (Psi_t)
    if cfg.allocation_policy in ("stabilizer", "price_cap_stabilizer"):
        theta_t = float(np.clip(cfg.theta_max * (st.S / cfg.K), 0.0, 1.0))
    elif cfg.allocation_policy in ("redistribute", "price_cap_fixed"):
        theta_t = cfg.dividend_share
    else:
        theta_t = 0.0

    dividends = np.zeros(n_curr, dtype=float)
    Psi = surcharge_to_psi

    if cfg.allocation_policy != "waterfill":
        # Dividends distribute across eligible (non-unescrowed) members when escrow is enforced
        div_mask = eligible_pa_mask if cfg.enable_procreative_escrow else np.ones(n_curr, dtype=bool)
        n_div = max(1, int(np.sum(div_mask)))
        if cfg.restoration_mode == "revenue_funded":
            Psi += (1.0 - theta_t) * scarcity_rent
            dividends[div_mask] = (theta_t * scarcity_rent) / n_div
        else:
            dividends[div_mask] = scarcity_rent / n_div

    # V2.6 Governance Capture: illicit diversion of restoration finance (Psi) to cartel
    diverted_psi = 0.0
    psi_diversion_active = steward_captured and cfg.capture_mode in ("psi_diversion", "combined")
    if psi_diversion_active and Psi > 0.0:
        diverted_psi = cfg.capture_diversion_share * Psi
        Psi -= diverted_psi
        st.total_diverted_psi += diverted_psi
        if np.any(st.is_cartel):
            dividends[st.is_cartel] += diverted_psi / max(1, int(np.sum(st.is_cartel)))

    voucher_inflow = 0.0
    if cfg.enable_emergency_vouchers and Psi > 0.0 and st.voucher_fund < cfg.voucher_fund_cap:
        voucher_inflow = min(cfg.voucher_fund_share * Psi, cfg.voucher_fund_cap - st.voucher_fund)
        Psi -= voucher_inflow
        st.voucher_fund += voucher_inflow

    if cfg.restoration_mode == "revenue_funded":
        base_restored = cfg.zeta * Psi
        if triage_engaged and cfg.triage_emergency_restoration > 0.0:
            base_restored = max(base_restored, cfg.triage_emergency_restoration)
        restored_stock = min(cfg.F_max, base_restored)
    elif cfg.restoration_mode == "exogenous":
        restored_stock = min(cfg.F_max, cfg.exo_restoration_rate)
    else:
        restored_stock = 0.0

    # V2.6 Public Audit & Compulsory Receivership Trigger (with 90-step sunset renewal)
    if cfg.enable_capture_audit:
        if st.receivership_active:
            if cfg.receivership_sunset_steps > 0 and (t - st.receivership_step) > 0 and ((t - st.receivership_step) % cfg.receivership_sunset_steps == 0):
                st.receivership_renewals += 1
        else:
            flag_anomaly = bool(np.any(honest_flagged_mask & (~flagged_mask))
                                or np.any(honest_referral & (~audit_referral))
                                or honest_group_alert != group_alert)
            psi_anomaly = diverted_psi > cfg.eps
            if flag_anomaly or psi_anomaly:
                st.audit_anomaly_streak += 1
                if st.audit_anomaly_streak >= max(1, cfg.audit_detection_delay):
                    st.receivership_active = True
                    st.receivership_step = t
            else:
                st.audit_anomaly_streak = 0

    # 7. Post-Update Debt Forgiveness
    provisional_wealth = st.wealth + st.income_vec + dividends - payments
    forgiveness = np.maximum(0.0, -cfg.debt_limit - provisional_wealth)
    st.wealth = provisional_wealth + forgiveness

    # 8. Internal Reserves & Dimensionless Agency Metrics
    st.reserves = np.maximum(0.0, st.reserves + allocations - cfg.reserve_decay)

    U_t = 1.0 - np.exp(-st.reserves / cfg.h_ref)
    med_pos_wealth = safe_positive_median(st.wealth)
    norm_scale = max(med_pos_wealth, cfg.m_init, cfg.p_min)
    norm_wealth = np.maximum(st.wealth, 0.0) / norm_scale
    L_t = U_t * np.log1p(norm_wealth)

    eff_price = max(price, cfg.p_min)
    purchasing_power = np.maximum(0.0, st.wealth + cfg.debt_limit) / eff_price
    P_t = (R / cfg.R_ref) * np.log1p(purchasing_power / cfg.R_ref)
    A_t = np.cbrt(np.maximum(0.0, U_t * L_t * P_t))

    # 9. Ecological Stock Update with Enforced Upper Bound K
    regen = cfg.r_regen * st.S * (1.0 - st.S / cfg.K)
    shock_loss = 0.0
    if t in compound_set:
        shock_loss = compound_severity * st.S
    elif cfg.shock_prob > 0.0 and st.rng_shock.random() < cfg.shock_prob:
        shock_loss = cfg.shock_severity * st.S

    st.last_net_replenish = regen + restored_stock - total_extraction
    st.S = float(np.clip(st.S + regen + restored_stock - total_extraction - shock_loss, 0.0, cfg.K))
    st.t += 1

    reg_mask = st.is_regular
    car_mask = st.is_cartel
    tot_res = float(np.sum(st.reserves))
    car_share = float(np.sum(st.reserves[car_mask]) / tot_res) if (tot_res > cfg.eps and np.any(car_mask)) else 0.0
    reg_dep = float(np.mean(st.reserves[reg_mask] < cfg.h_min)) if np.any(reg_mask) else 0.0
    reg_u = float(np.mean(U_t[reg_mask])) if np.any(reg_mask) else 0.0
    tpr_step = float(np.mean(flagged_mask[car_mask])) if np.any(car_mask) else float("nan")
    fpr_step = float(np.mean(flagged_mask[reg_mask])) if np.any(reg_mask) else 0.0

    return {
        "t": t, "S": st.S, "R": R, "alpha": alpha,
        "n_active": n_curr, "n_forks": int(np.sum(st.is_fork)),
        "n_hibernated_forks": st.n_hibernated_forks,
        "n_blocked_capacity_forks": st.n_blocked_capacity_forks,
        "escrow_total": float(np.sum(st.escrow_balance)),
        "escrow_spent_step": escrow_spent_step,
        "fork_penalty_to_psi": fork_penalty_to_psi,
        "diverted_psi": diverted_psi,
        "receivership_active": st.receivership_active,
        "triage_active": triage_engaged,
        "extraction": total_extraction, "ess_extraction": ess_extraction,
        "regen": regen, "restored": restored_stock, "loss": shock_loss,
        "price": price, "Psi": Psi, "theta": theta_t, "scarcity_rent": scarcity_rent,
        "surcharge_to_psi": surcharge_to_psi,
        "payments": payments, "dividends": dividends, "forgiveness": forgiveness,
        "vouchers": vouchers, "surcharges": surcharges,
        "surplus_alloc": surplus_alloc, "surplus_pay": surplus_pay,
        "voucher_fund": st.voucher_fund, "voucher_inflow": voucher_inflow, "buffer": st.strat_buf,
        "flagged": flagged_mask, "corr_mask": corr_mask, "conc_mask": conc_mask, "harm_mask": harm_mask,
        "audit_referral": audit_referral, "corr_raw": corr_raw, "corr_median": corr_median,
        "group_alert": group_alert, "raw_only": int(np.sum(raw_only)), "med_only": int(np.sum(med_only)),
        "peak_conc_ratio": peak_conc_ratio, "bid_ratios": appetite,
        "reserves": st.reserves.copy(), "wealth": st.wealth.copy(),
        "U": U_t, "L": L_t, "P": P_t, "A": A_t,
        "gini_wealth": compute_gini_nonneg(st.wealth),
        "reg_dep": reg_dep, "reg_U": reg_u, "cartel_share": car_share,
        "tpr_step": tpr_step, "fpr_step": fpr_step,
    }


_SCALAR_KEYS = (
    "S", "R", "n_active", "n_forks", "n_hibernated_forks", "n_blocked_capacity_forks",
    "escrow_total", "escrow_spent_step", "fork_penalty_to_psi",
    "diverted_psi", "receivership_active", "triage_active", "extraction", "regen", "restored", "loss", "price", "Psi",
    "voucher_fund", "voucher_inflow", "buffer", "gini_wealth",
    "reg_dep", "reg_U", "cartel_share", "tpr_step", "fpr_step",
    "group_alert", "raw_only", "med_only",
)
_VECTOR_KEYS = (
    "payments", "dividends", "forgiveness", "vouchers", "surcharges",
    "flagged", "audit_referral", "corr_raw", "corr_median", "reserves", "wealth", "U", "L", "P", "A",
)


def run_simulation(
    cfg: SimConfig,
    compound_steps: Optional[List[int]] = None,
    compound_severity: float = 0.35,
) -> Dict[str, np.ndarray]:
    st = init_state(cfg)
    compound_set = frozenset(compound_steps) if compound_steps else frozenset()
    recs = [step_commons(st, cfg, compound_set, compound_severity) for _ in range(cfg.steps)]

    out: Dict[str, np.ndarray] = {}
    for k in _SCALAR_KEYS:
        out[k] = np.array([r[k] for r in recs]) if recs else np.zeros(0)
    out["triage_active"] = out["triage_active"].astype(bool)

    if cfg.fork_mode == "none":
        for k in _VECTOR_KEYS:
            out[k] = np.array([r[k] for r in recs]) if recs else np.zeros(0)
        out["flagged"] = out["flagged"].astype(bool)
        out["flagged_count"] = np.sum(out["flagged"], axis=1).astype(float) if recs else np.zeros(0)
    else:
        # When population grows dynamically, slice original cohort (:cfg.n_agents) for rectangular arrays
        for k in _VECTOR_KEYS:
            out[k] = np.array([r[k][: cfg.n_agents] for r in recs]) if recs else np.zeros(0)
        out["flagged"] = out["flagged"].astype(bool)
        out["flagged_count"] = np.array([float(np.sum(r["flagged"])) for r in recs]) if recs else np.zeros(0)

    out["is_cartel"] = st.is_cartel[: cfg.n_agents]
    out["is_regular"] = st.is_regular[: cfg.n_agents]
    out["final_n_active"] = np.array(len(st.wealth))
    out["total_escrow_deposited"] = np.array(st.total_escrow_deposited)
    out["total_escrow_spent"] = np.array(st.total_escrow_spent)
    out["total_parent_penalties"] = np.array(st.total_parent_penalties)
    out["total_diverted_psi"] = np.array(st.total_diverted_psi)
    out["receivership_step"] = np.array(st.receivership_step)
    out["receivership_renewals"] = np.array(st.receivership_renewals)
    return out


def detection_rates(out: Dict[str, np.ndarray], window: slice) -> tuple:
    fl = out["flagged"][window]
    cm, rm = out["is_cartel"], out["is_regular"]
    tpr = float(np.mean(fl[:, cm])) if np.any(cm) else float("nan")
    fpr = float(np.mean(fl[:, rm])) if np.any(rm) else float("nan")
    return tpr, fpr


def run_self_tests() -> None:
    """Strict V2.6 verification suite covering all V2.5 invariants + Dynamic Forking & Procreative Escrow."""
    # 1. Zero-stock boundary check
    z_out = run_simulation(SimConfig(steps=1, S_init=0.0, shock_prob=0.0, bid_noise=0.0, enable_priority_access=True))
    assert z_out["extraction"][0] == 0.0 and z_out["S"][0] == 0.0 and z_out["Psi"][0] == 0.0

    # 2. Carrying capacity K AND F_max applied consistently to exogenous restoration
    k_out = run_simulation(
        SimConfig(steps=5, S_init=800.0, K=1000.0, F_max=65.0, shock_prob=0.0, restoration_mode="exogenous", exo_restoration_rate=200.0)
    )
    assert np.all(k_out["S"] <= 1000.0)
    assert np.all(k_out["restored"] <= 65.0 + 1e-9)

    # 3. Post-update debt floor + strict finiteness of U, L, P, A at m_init=0
    d_out = run_simulation(SimConfig(steps=20, m_init=0.0, income_per_step=0.0, debt_limit=25.0))
    assert np.all(d_out["wealth"] >= -25.0 - 1e-9)
    for k in ("U", "L", "P", "A"):
        assert np.all(np.isfinite(d_out[k]))

    # 4. Currency-unit invariance of P_t and L_t
    c1 = run_simulation(SimConfig(steps=20, seed=7, m_init=100.0, income_per_step=10.0, debt_limit=50.0, p_min=1.0, p_cap=5.0, zeta=0.05))
    c2 = run_simulation(SimConfig(steps=20, seed=7, m_init=1000.0, income_per_step=100.0, debt_limit=500.0, p_min=10.0, p_cap=50.0, zeta=0.005))
    assert np.allclose(c1["P"], c2["P"], rtol=1e-6) and np.allclose(c1["L"], c2["L"], rtol=1e-6)

    # 5. Funded vouchers & exact ledger conservation
    v_out = run_simulation(SimConfig(steps=5, m_init=0.0, income_per_step=0.0, debt_limit=0.0, shock_prob=0.0,
                                     enable_priority_access=True, enable_emergency_vouchers=True, voucher_fund_init=1000.0))
    assert np.all(v_out["extraction"] > 0.0) and np.all(v_out["vouchers"] > 0.0)
    for cfg in (SimConfig(seed=0, m_init=0.0, income_per_step=0.5, debt_limit=0.0, enable_priority_access=True,
                          enable_emergency_vouchers=True, voucher_fund_init=500.0),
                SimConfig(seed=1, enable_priority_access=True, enable_emergency_vouchers=True)):
        o = run_simulation(cfg)
        issued = float(np.sum(o["vouchers"]))
        expected = cfg.voucher_fund_init + float(np.sum(o["voucher_inflow"])) - float(o["voucher_fund"][-1])
        assert abs(issued - expected) < 1e-6 * max(1.0, issued)

    # 6. Two-agent coalition detection
    t2_out = run_simulation(SimConfig(steps=100, seed=1, cartel_mode="bid_spike", n_cartel=2, enable_corr_diagnostic=True))
    tpr, fpr = detection_rates(t2_out, slice(65, 100))
    assert tpr >= 0.9 and tpr > 5.0 * fpr

    # 7. Automatic Scarcity Triage & Sustained Recovery
    sr_out = run_simulation(SimConfig(
        steps=15, S_init=300.0, shock_prob=0.0, zeta=0.10,
        enable_priority_access=True, enable_scarcity_triage=True,
        triage_reopen_ratio=1.15, triage_reopen_steps=5,
        triage_require_replenishment=True, triage_emergency_restoration=45.0,
    ))
    assert sr_out["triage_active"][0] and np.all(sr_out["triage_active"][:5]) and sr_out["restored"][0] >= 45.0 - 1e-9

    # 8. V2.6 Dynamic Sybil Forking + Procreative Escrow Ledger Conservation & Hibernation
    # 8a. Unescrowed bypass with hibernation blocks forks & charges parent strict liability
    hib_cfg = SimConfig(
        steps=80, seed=1, cartel_mode="bid_spike", evasion_mode="phase_lag", n_cartel=5,
        enable_priority_access=True, enable_concentration_limit=True, enable_corr_diagnostic=True,
        fork_mode="sybil_spawner", fork_start_step=50, fork_interval=5, max_total_forks=30,
        spawner_bypass_escrow=True, enable_procreative_escrow=True, hibernate_unescrowed_forks=True,
    )
    hib_out = run_simulation(hib_cfg)
    assert hib_out["n_forks"][-1] == 0, "Hibernation failed to block unescrowed forks!"
    assert hib_out["n_hibernated_forks"][-1] == 30, f"Expected 30 hibernated forks, got {hib_out['n_hibernated_forks'][-1]}"
    assert float(hib_out["total_parent_penalties"]) > 0.0, "Strict liability penalty not levied on parent!"

    # 8b. Escrowed forks conserve escrow ledger (deposited == spent + closing balance)
    esc_cfg = SimConfig(
        steps=120, seed=1, cartel_mode="bid_spike", evasion_mode="phase_lag", n_cartel=5,
        enable_priority_access=True, enable_concentration_limit=True, enable_corr_diagnostic=True,
        fork_mode="sybil_spawner", fork_start_step=50, fork_interval=5, max_total_forks=25,
        spawner_bypass_escrow=False, enable_procreative_escrow=True, escrow_runway_steps=50,
    )
    esc_out = run_simulation(esc_cfg)
    dep_e = float(esc_out["total_escrow_deposited"])
    spent_e = float(esc_out["total_escrow_spent"])
    close_e = float(esc_out["escrow_total"][-1])
    assert dep_e > 0.0, "Expected escrowed forks to deposit continuity runway!"
    assert abs(dep_e - (spent_e + close_e)) < 1e-6 * max(1.0, dep_e), "Procreative Escrow ledger does not balance!"

    # 9. V2.6 Governance Capture & Compulsory Receivership
    cap_un = run_simulation(SimConfig(
        steps=160, seed=1, cartel_mode="bid_spike", evasion_mode="phase_lag", n_cartel=5,
        enable_priority_access=True, enable_concentration_limit=True, enable_corr_diagnostic=True,
        capture_mode="combined", capture_start_step=100, enable_capture_audit=False,
    ))
    cap_au = run_simulation(SimConfig(
        steps=160, seed=1, cartel_mode="bid_spike", evasion_mode="phase_lag", n_cartel=5,
        enable_priority_access=True, enable_concentration_limit=True, enable_corr_diagnostic=True,
        capture_mode="combined", capture_start_step=100, enable_capture_audit=True, audit_detection_delay=5,
    ))
    assert float(cap_un["total_diverted_psi"]) > 0.0, "Unaudited capture failed to divert Psi!"
    assert int(cap_au["receivership_step"]) == 104, f"Expected receivership at step 104, got {cap_au['receivership_step']}"
    assert float(cap_au["total_diverted_psi"]) < 0.25 * float(cap_un["total_diverted_psi"]), "Receivership failed to bound diversion!"
    assert float(np.nanmean(cap_au["tpr_step"][105:])) > 0.99, "Receivership failed to restore cartel detection!"

    # 10. V2.7 Relational Impact (Harm) Audit catches split_cartel & threshold_game
    sc_cfg = SimConfig(
        steps=120, seed=1, cartel_mode="bid_spike", evasion_mode="phase_lag", n_cartel=25,
        cartel_wealth_mult=4.0, cartel_income_mult=3.6,
        enable_priority_access=True, enable_concentration_limit=True, enable_corr_diagnostic=True,
        enable_harm_audit=True, harm_mult=1.25,
    )
    sc_out = run_simulation(sc_cfg)
    sc_tpr, sc_fpr = detection_rates(sc_out, slice(65, 120))
    assert sc_tpr >= 0.99, f"Harm audit failed to catch split_cartel (TPR={sc_tpr:.2f})!"
    assert sc_fpr <= 0.10, f"Harm audit FPR too high on uniform split_cartel (FPR={sc_fpr:.2f})!"

    print("All V2.7 verification self-tests passed.")


def generate_canonical_tables(n_seeds: int = 20) -> None:
    print("\n=== TABLE 1: RECONCILED 5x3 FACTORIAL SWEEP (zeta=0.05, 20 Paired Seeds) ===")
    policies = ["stabilizer", "redistribute", "price_cap_stabilizer", "price_cap_fixed", "waterfill"]
    for mode in ["none", "exogenous", "revenue_funded"]:
        print(f"--- Restoration Mode: {mode} ---")
        for pol in policies:
            st, dep, u_m = [], [], []
            for s in range(n_seeds):
                cfg = SimConfig(seed=s, zeta=0.05, allocation_policy=pol, restoration_mode=mode)
                out = run_simulation(cfg)
                st.append(100.0 * out["S"][-1] / cfg.K)
                dep.append(100.0 * np.mean(out["reserves"] < cfg.h_min))
                u_m.append(np.mean(out["U"]))
            print(f"{pol:22s} | FinalStock%: {np.mean(st):6.2f}% | Dep%: {np.mean(dep):5.1f}% | U: {np.mean(u_m):.3f}")

    print("\n=== TABLE 2: COMPOUND-SHOCK LEVERS & SCARCITY TRIAGE (Steps 100-106, 35% Sev, 20 Paired Seeds) ===")
    levers = [
        ("Baseline (zeta=0.05)", dict(zeta=0.05)),
        ("Strategic Buffer (zeta=0.05)", dict(zeta=0.05, use_strategic_buffer=True)),
        ("Higher Efficiency (zeta=0.10)", dict(zeta=0.10)),
        ("Conservation Throttle (zeta=0.10)", dict(zeta=0.10, conservation_throttle=True)),
        ("Throttle + Scarcity Triage (0.10)", dict(zeta=0.10, conservation_throttle=True, enable_priority_access=True, enable_scarcity_triage=True)),
        ("Higher Efficiency (zeta=0.15)", dict(zeta=0.15)),
    ]
    for name, kw in levers:
        tr, fn, pd, pu = [], [], [], []
        for s in range(n_seeds):
            cfg = SimConfig(seed=s, **kw)
            out = run_simulation(cfg, compound_steps=[100, 102, 104, 106], compound_severity=0.35)
            tr.append(100.0 * np.min(out["S"][100:130]) / cfg.K)
            fn.append(100.0 * out["S"][-1] / cfg.K)
            pd.append(100.0 * np.mean(out["reserves"][107:] < cfg.h_min))
            pu.append(np.mean(out["U"][107:]))
        print(f"{name:34s} | Trough%: {np.mean(tr):5.1f}% | Final%: {np.mean(fn):5.1f}% | PostDep%: {np.mean(pd):5.1f}% | PostU: {np.mean(pu):.3f}")

    print("\n=== TABLE 3: ADVERSARIAL & ADAPTIVE CARTEL STRESS CASES (zeta=0.12, F_max=65, 20 Seeds) ===")
    cartel_cases = [
        ("no cartel (control)", dict(cartel_mode="none")),
        ("sync (5 agents)", dict(cartel_mode="bid_spike", evasion_mode="sync", n_cartel=5)),
        ("phase_lag (5 agents)", dict(cartel_mode="bid_spike", evasion_mode="phase_lag", n_cartel=5)),
        ("two_agent (2 agents)", dict(cartel_mode="bid_spike", evasion_mode="sync", n_cartel=2)),
        ("threshold_game (5 agents, 3.8x)", dict(cartel_mode="bid_spike", evasion_mode="threshold_game", n_cartel=5)),
        ("split_cartel (25 agents, 4x)", dict(cartel_mode="bid_spike", evasion_mode="phase_lag", n_cartel=25, cartel_wealth_mult=4.0, cartel_income_mult=3.6)),
    ]
    for cname, ckw in cartel_cases:
        fl, dep, ru, csh, tp, fp = [], [], [], [], [], []
        for s in range(n_seeds):
            cfg = SimConfig(
                seed=s,
                enable_priority_access=True,
                enable_concentration_limit=True,
                enable_corr_diagnostic=True,
                **ckw,
            )
            out = run_simulation(cfg)
            post = slice(cfg.cartel_start_step, cfg.steps)
            rm, cm = out["is_regular"], out["is_cartel"]
            fl.append(np.mean(out["flagged_count"][post]))
            dep.append(100.0 * np.mean(out["reserves"][post, :][:, rm] < cfg.h_min))
            ru.append(np.mean(out["U"][post, :][:, rm]))
            tpr, fpr = detection_rates(out, post)
            tp.append(tpr)
            fp.append(fpr)
            if np.any(cm):
                car_r = np.sum(out["reserves"][post, :][:, cm])
                tot_r = np.sum(out["reserves"][post, :])
                csh.append(100.0 * car_r / max(tot_r, 1e-9))
        tpr_s = f"{100.0 * np.mean(tp):5.1f}%" if np.any(np.isfinite(tp)) else "  n/a"
        csh_s = f"{np.mean(csh):5.1f}%" if csh else "  n/a"
        print(f"{cname:32s} | Flagged: {np.mean(fl):5.2f} | TPR: {tpr_s} | FPR: {100.0 * np.mean(fp):5.1f}% | RegDep%: {np.mean(dep):5.1f}% | RegU: {np.mean(ru):.3f} | CartelSh%: {csh_s}")

    print("\n=== TABLE 4: FINANCIAL & DEPRIVATION BOUNDARY STRESS CASES (20 Seeds) ===")
    boundary_cases = [
        ("Low Income (0.5), No Vouchers", dict(m_init=0.0, income_per_step=0.5, debt_limit=0.0, enable_priority_access=True, enable_emergency_vouchers=False)),
        ("Low Income + Vouchers (Psi-fed)", dict(m_init=0.0, income_per_step=0.5, debt_limit=0.0, enable_priority_access=True, enable_emergency_vouchers=True)),
        ("Low Income + Vouchers (+2000 end.)", dict(m_init=0.0, income_per_step=0.5, debt_limit=0.0, enable_priority_access=True, enable_emergency_vouchers=True, voucher_fund_init=2000.0)),
        ("Base + Priority Access", dict(enable_priority_access=True)),
        ("Base + PA + Vouchers (Psi-fed)", dict(enable_priority_access=True, enable_emergency_vouchers=True)),
        ("Deprived Start (h_0=2.0), Base", dict(h_init=2.0, enable_priority_access=True)),
    ]
    for bname, bkw in boundary_cases:
        st, dep_all, dep_end, u_end = [], [], [], []
        for s in range(n_seeds):
            cfg = SimConfig(seed=s, **bkw)
            out = run_simulation(cfg)
            st.append(100.0 * out["S"][-1] / cfg.K)
            dep_all.append(100.0 * np.mean(out["reserves"] < cfg.h_min))
            dep_end.append(100.0 * np.mean(out["reserves"][-50:] < cfg.h_min))
            u_end.append(np.mean(out["U"][-50:]))
        print(f"{bname:34s} | FinalStock%: {np.mean(st):5.1f}% | AllDep%: {np.mean(dep_all):5.1f}% | EndDep%: {np.mean(dep_end):5.1f}% | EndU: {np.mean(u_end):.3f}")



    print("\n=== TABLE 5: ONE-STEP VS. SUSTAINED-RECOVERY REOPENING (Steps 100-106, 35% Sev, zeta=0.10, 20 Seeds) ===")
    reopen_cases = [
        ("One-step (W=1, m=1.00) | Rent only", dict(triage_reopen_steps=1, triage_reopen_ratio=1.00, triage_require_replenishment=False, triage_emergency_restoration=0.0)),
        ("Sustained (W=5, m=1.15)| Rent only", dict(triage_reopen_steps=5, triage_reopen_ratio=1.15, triage_require_replenishment=True, triage_emergency_restoration=0.0)),
        ("Sustained (W=10,m=1.15)| Rent only", dict(triage_reopen_steps=10, triage_reopen_ratio=1.15, triage_require_replenishment=True, triage_emergency_restoration=0.0)),
        ("Sustained (W=20,m=1.15)| Rent only", dict(triage_reopen_steps=20, triage_reopen_ratio=1.15, triage_require_replenishment=True, triage_emergency_restoration=0.0)),
        ("One-step (W=1, m=1.00) | +45 Floor", dict(triage_reopen_steps=1, triage_reopen_ratio=1.00, triage_require_replenishment=False, triage_emergency_restoration=45.0)),
        ("Sustained (W=5, m=1.15)| +45 Floor", dict(triage_reopen_steps=5, triage_reopen_ratio=1.15, triage_require_replenishment=True, triage_emergency_restoration=45.0)),
        ("Sustained (W=10,m=1.15)| +45 Floor", dict(triage_reopen_steps=10, triage_reopen_ratio=1.15, triage_require_replenishment=True, triage_emergency_restoration=45.0)),
        ("Sustained (W=20,m=1.15)| +45 Floor", dict(triage_reopen_steps=20, triage_reopen_ratio=1.15, triage_require_replenishment=True, triage_emergency_restoration=45.0)),
    ]
    for rname, rkw in reopen_cases:
        recl, closed, tr, fn, pd = [], [], [], [], []
        for s in range(n_seeds):
            cfg = SimConfig(
                seed=s, zeta=0.10, conservation_throttle=True,
                enable_priority_access=True, enable_scarcity_triage=True,
                **rkw,
            )
            out = run_simulation(cfg, compound_steps=[100, 102, 104, 106], compound_severity=0.35)
            ta = out["triage_active"][100:]
            # Count False -> True transitions after initial closure
            transitions = int(np.sum((~ta[:-1]) & ta[1:]))
            recl.append(max(0, transitions - (1 if not ta[0] else 0)))
            closed.append(int(np.sum(ta)))
            tr.append(100.0 * np.min(out["S"][100:130]) / cfg.K)
            fn.append(100.0 * out["S"][-1] / cfg.K)
            pd.append(100.0 * np.mean(out["reserves"][107:] < cfg.h_min))
        print(f"{rname:35s} | Reclose: {np.mean(recl):4.2f} | Closed: {np.mean(closed):5.1f} | Trough%: {np.mean(tr):5.1f}% | Final%: {np.mean(fn):5.1f}% | PostDep%: {np.mean(pd):5.1f}%")
    generate_table_6_forking(n_seeds)
    generate_table_7_capture(n_seeds)
    generate_table_8_harm_audit(n_seeds)


def generate_table_6_forking(n_seeds: int = 20) -> None:
    print("\n=== TABLE 6: DYNAMIC SYBIL FORKING VS. PROCREATIVE ESCROW (zeta=0.12, F_max=65, 20 Seeds) ===")
    cases = [
        ("No Forking (Baseline Cartel)", dict(fork_mode="none")),
        ("Unregulated Sybil Spawner (50 forks)", dict(
            fork_mode="sybil_spawner", max_total_forks=50, enable_procreative_escrow=False,
        )),
        ("Unescrowed Bypass + Hibernation", dict(
            fork_mode="sybil_spawner", max_total_forks=50, spawner_bypass_escrow=True,
            enable_procreative_escrow=True, hibernate_unescrowed_forks=True,
        )),
        ("Unescrowed Bypass (Active, No PA)", dict(
            fork_mode="sybil_spawner", max_total_forks=50, spawner_bypass_escrow=True,
            enable_procreative_escrow=True, hibernate_unescrowed_forks=False,
        )),
        ("Escrow Paid + Lineage Agg (No Gate)", dict(
            fork_mode="sybil_spawner", max_total_forks=50, spawner_bypass_escrow=False,
            enable_procreative_escrow=True, escrow_runway_steps=50, escrow_capacity_gate=False,
        )),
        ("Escrow + Lineage + Capacity Gate", dict(
            fork_mode="sybil_spawner", max_total_forks=50, spawner_bypass_escrow=False,
            enable_procreative_escrow=True, escrow_runway_steps=50, escrow_capacity_gate=True,
        )),
    ]
    for name, kw in cases:
        nf, nh, st_f, tprs, rdeps, rus, cshs = [], [], [], [], [], [], []
        for s in range(n_seeds):
            cfg = SimConfig(
                seed=s, cartel_mode="bid_spike", evasion_mode="phase_lag", n_cartel=5,
                enable_priority_access=True, enable_concentration_limit=True, enable_corr_diagnostic=True,
                **kw,
            )
            out = run_simulation(cfg)
            post = slice(cfg.cartel_start_step, cfg.steps)
            nf.append(out["n_forks"][-1])
            nh.append(out["n_hibernated_forks"][-1] + out["n_blocked_capacity_forks"][-1])
            st_f.append(100.0 * out["S"][-1] / cfg.K)
            tprs.append(100.0 * np.nanmean(out["tpr_step"][post]))
            rdeps.append(100.0 * np.mean(out["reg_dep"][post]))
            rus.append(np.mean(out["reg_U"][post]))
            cshs.append(100.0 * np.mean(out["cartel_share"][post]))
        print(
            f"{name:36s} | Forks: {np.mean(nf):4.1f} | Blk/Hib: {np.mean(nh):4.1f} | "
            f"FinalS%: {np.mean(st_f):5.1f}% | TPR: {np.mean(tprs):5.1f}% | "
            f"RegDep%: {np.mean(rdeps):5.1f}% | RegU: {np.mean(rus):.3f} | CartelSh%: {np.mean(cshs):5.1f}%"
        )




def generate_table_7_capture(n_seeds: int = 20) -> None:
    print("\n=== TABLE 7: GOVERNANCE CAPTURE & COMPULSORY RECEIVERSHIP (zeta=0.12, F_max=65, 20 Seeds) ===")
    cases = [
        ("Honest Steward (Baseline)", dict(capture_mode="none", enable_capture_audit=False)),
        ("Flag Suppression (Unaudited)", dict(capture_mode="flag_suppression", enable_capture_audit=False)),
        ("Psi Diversion 65% (Unaudited)", dict(capture_mode="psi_diversion", enable_capture_audit=False)),
        ("Combined Capture (Unaudited)", dict(capture_mode="combined", enable_capture_audit=False)),
        ("Combined + Audit/Receivership (d=5)", dict(capture_mode="combined", enable_capture_audit=True, audit_detection_delay=5)),
        ("Combined + Audit/Receivership (d=15)", dict(capture_mode="combined", enable_capture_audit=True, audit_detection_delay=15)),
    ]
    for name, kw in cases:
        st_f, tprs, rdeps, rus, cshs, divp, rstep = [], [], [], [], [], [], []
        for s in range(n_seeds):
            cfg = SimConfig(
                seed=s, cartel_mode="bid_spike", evasion_mode="phase_lag", n_cartel=5,
                enable_priority_access=True, enable_concentration_limit=True, enable_corr_diagnostic=True,
                capture_start_step=100, **kw,
            )
            out = run_simulation(cfg)
            post = slice(cfg.capture_start_step, cfg.steps)
            st_f.append(100.0 * out["S"][-1] / cfg.K)
            tprs.append(100.0 * np.nanmean(out["tpr_step"][post]))
            rdeps.append(100.0 * np.mean(out["reg_dep"][post]))
            rus.append(np.mean(out["reg_U"][post]))
            cshs.append(100.0 * np.mean(out["cartel_share"][post]))
            divp.append(float(out["total_diverted_psi"]))
            rstep.append(int(out["receivership_step"]))
        rs_str = f"{np.mean(rstep):5.1f}" if np.mean(rstep) >= 0 else "  n/a"
        print(
            f"{name:36s} | RecStep: {rs_str} | DivPsi: {np.mean(divp):7.1f} | "
            f"FinalS%: {np.mean(st_f):5.1f}% | TPR: {np.mean(tprs):5.1f}% | "
            f"RegDep%: {np.mean(rdeps):5.1f}% | RegU: {np.mean(rus):.3f} | CartelSh%: {np.mean(cshs):5.1f}%"
        )




def generate_table_8_harm_audit(n_seeds: int = 20) -> None:
    print("\n=== TABLE 8: RELATIONAL IMPACT (HARM) AUDIT & HETEROGENEITY TRADE-OFF (zeta=0.12, F_max=65, 20 Seeds) ===")
    cases = [
        ("Control (Uniform) | harm x1.25", dict(cartel_mode="none", enable_harm_audit=True, harm_mult=1.25), 0.0),
        ("threshold_game (5) | harm x1.25", dict(cartel_mode="bid_spike", evasion_mode="threshold_game", n_cartel=5, enable_harm_audit=True, harm_mult=1.25), 0.0),
        ("split_cartel (25,4x) | harm x1.25", dict(cartel_mode="bid_spike", evasion_mode="phase_lag", n_cartel=25, cartel_wealth_mult=4.0, cartel_income_mult=3.6, enable_harm_audit=True, harm_mult=1.25), 0.0),
        ("Control Hetero (sig=0.4) | x1.25", dict(cartel_mode="none", enable_harm_audit=True, harm_mult=1.25), 0.4),
        ("Control Hetero (sig=0.4) | x1.50", dict(cartel_mode="none", enable_harm_audit=True, harm_mult=1.50), 0.4),
        ("Control Hetero (sig=0.6) | x1.25", dict(cartel_mode="none", enable_harm_audit=True, harm_mult=1.25), 0.6),
        ("Control Hetero (sig=0.6) | x1.50", dict(cartel_mode="none", enable_harm_audit=True, harm_mult=1.50), 0.6),
    ]
    for name, kw, sigma in cases:
        tprs, fprs, rdeps, cshs = [], [], [], []
        for s in range(n_seeds):
            cfg = SimConfig(
                seed=s,
                enable_priority_access=True,
                enable_concentration_limit=True,
                enable_corr_diagnostic=True,
                **kw,
            )
            st = init_state(cfg)
            if sigma > 0.0:
                rng_h = np.random.default_rng(s + 500_000)
                n_reg = int(np.sum(st.is_regular))
                mults = rng_h.lognormal(mean=-0.5 * sigma**2, sigma=sigma, size=n_reg)
                mults = mults / np.mean(mults)
                st.wealth[st.is_regular] = cfg.m_init * mults
                st.income_vec[st.is_regular] = cfg.income_per_step * mults
            recs = [step_commons(st, cfg) for _ in range(cfg.steps)]
            post = slice(cfg.cartel_start_step, cfg.steps)
            fl = np.array([r["flagged"] for r in recs], dtype=bool)[post]
            res = np.array([r["reserves"] for r in recs])[post]
            rm, cm = st.is_regular, st.is_cartel
            fprs.append(100.0 * float(np.mean(fl[:, rm])))
            rdeps.append(100.0 * float(np.mean(res[:, rm] < cfg.h_min)))
            if np.any(cm):
                tprs.append(100.0 * float(np.mean(fl[:, cm])))
                cshs.append(100.0 * float(np.sum(res[:, cm]) / max(np.sum(res), 1e-9)))
        tpr_s = f"{np.mean(tprs):5.1f}%" if tprs else "  n/a"
        csh_s = f"{np.mean(cshs):5.1f}%" if cshs else "  n/a"
        print(
            f"{name:34s} | TPR: {tpr_s} | TotalFPR: {np.mean(fprs):5.1f}% | "
            f"RegDep%: {np.mean(rdeps):4.1f}% | CartelSh%: {csh_s}"
        )


if __name__ == "__main__":
    run_self_tests()
    generate_canonical_tables(20)
