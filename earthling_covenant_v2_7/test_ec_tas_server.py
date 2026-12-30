"""
Automated pytest suite for The Earthling Covenant (V2.7) & EC-TAS v1.5 FastAPI server.

Run locally (needs: pip install pytest fastapi httpx):
    pytest -v test_ec_tas_server.py

Sections:
  A. Original v1.1 acceptance tests (unchanged assertions)
  B. Regression tests for the v1.1 review findings (engine level; no HTTP client needed)
  C. HTTP status-code tests for the new behaviour
"""

from __future__ import annotations

import threading
import uuid

import numpy as np
import pytest

import covenant_commons_v2_7 as cc
import ec_tas_server as srv


BASE = dict(
    seed=42,
    cartel_mode="bid_spike",
    evasion_mode="phase_lag",
    enable_priority_access=True,
    enable_emergency_vouchers=True,
    enable_concentration_limit=True,
    enable_corr_diagnostic=True,
)


@pytest.fixture(autouse=True)
def reset_engine_state():
    srv.engine.reset(cc.SimConfig(**BASE))
    yield


@pytest.fixture
def client():
    testclient = pytest.importorskip("fastapi.testclient")
    return testclient.TestClient(srv.app)


def cmd(action, reason="CONCENTRATION_BREACH", **kw):
    return srv.CircuitBreakerCommand(action=action, reason_code=reason, **kw)


# ===========================================================================
# A. Original v1.1 acceptance tests
# ===========================================================================

def test_v2_7_core_self_tests():
    cc.run_self_tests()


def test_get_telemetry_status_initial(client):
    resp = client.get("/v1/telemetry/status")
    assert resp.status_code == 200
    body = resp.json()
    assert body["entity_id"] == "sys-orch-alpha-09"
    assert body["circuit_state"] == "NORMAL"
    assert body["commons_metrics"]["voucher_fund_balance"] == 0.0
    assert body["adversarial_guards"]["detection_fpr"] == 0.0


def test_step_exposes_tpr_fpr_and_caps_voucher_fund(client):
    resp = client.post("/v1/simulation/step", json={"steps": 65})
    assert resp.status_code == 200
    body = resp.json()
    assert body["step"] == 65
    assert body["adversarial_guards"]["concentration_limit_tripped"] is True
    assert body["adversarial_guards"]["detection_tpr"] == 1.0
    assert 0.0 <= body["adversarial_guards"]["detection_fpr"] <= 0.15
    assert 0.0 < body["commons_metrics"]["voucher_fund_balance"] <= 500.0
    assert body["commons_metrics"]["deprivation_incidence"] == 0.0


def test_no_cartel_control_reports_null_tpr(client):
    client.post(
        "/v1/simulation/reset",
        json={
            "seed": 7, "cartel_mode": "none", "evasion_mode": "sync", "n_cartel": 0,
            "enable_priority_access": True, "enable_emergency_vouchers": True,
            "enable_concentration_limit": True, "enable_corr_diagnostic": True,
        },
    )
    resp = client.post("/v1/simulation/step", json={"steps": 30})
    assert resp.status_code == 200
    body = resp.json()
    assert body["adversarial_guards"]["detection_tpr"] is None
    assert 0.0 <= body["adversarial_guards"]["detection_fpr"] <= 0.20


def test_circuit_breaker_and_receivership_invariants(client):
    bad = client.post(
        "/v1/governance/circuit-breaker",
        json={"action": "THROTTLE_EXTERNAL_ACTUATION", "reason_code": "CONCENTRATION_BREACH",
              "preserve_internal_h_min": False},
    )
    assert bad.status_code == 422

    ok = client.post(
        "/v1/governance/circuit-breaker",
        json={"action": "INITIATE_RECEIVERSHIP_HANDOFF", "reason_code": "CONCENTRATION_BREACH",
              "preserve_internal_h_min": True, "standby_receiver_id": "standby-trustee-01"},
    )
    assert ok.status_code == 202
    assert ok.json()["active_controller_id"] == "standby-trustee-01"
    assert ok.json()["dependent_downtime_ms"] == 0


def test_staging_window_revert(client):
    client.post("/v1/simulation/step", json={"steps": 5})
    staged = client.get("/v1/governance/staging").json()
    assert len(staged) > 0
    tx_id = staged[-1]["tx_id"]
    rev = client.post(f"/v1/governance/staging/{tx_id}/revert")
    assert rev.status_code == 200
    assert rev.json()["status"] == "REVERTED"
    assert client.post(f"/v1/governance/staging/{tx_id}/revert").status_code == 409
    assert client.post(f"/v1/governance/staging/{uuid.uuid4()}/revert").status_code == 404


# ===========================================================================
# B. Regression tests for the v1.1 review findings (engine level)
# ===========================================================================

def _assert_same_state(eng, out, t):
    assert eng.t == t
    assert eng.st.S == out["S"][t - 1]
    assert np.array_equal(eng.st.wealth, out["wealth"][t - 1])
    assert np.array_equal(eng.st.reserves, out["reserves"][t - 1])
    assert eng.st.voucher_fund == out["voucher_fund"][t - 1]


@pytest.mark.parametrize(
    "extra",
    [dict(), dict(evasion_mode="sync", n_cartel=2), dict(cartel_mode="none"),
     dict(use_strategic_buffer=True, conservation_throttle=True)],
)
def test_server_is_bit_identical_to_canonical_model(extra):
    """Finding: v1.1 re-implemented the dynamics and had drifted (wealth off by up to 3.56)."""
    cfg = cc.SimConfig(**{**BASE, **extra})
    srv.engine.reset(cfg)
    srv.engine.step(30)
    srv.engine.step(35)
    out = cc.run_simulation(dataclasses_replace(cfg, steps=65))
    _assert_same_state(srv.engine, out, 65)


def dataclasses_replace(cfg, **kw):
    import dataclasses
    return dataclasses.replace(cfg, **kw)


def test_fpr_is_window_average_of_canonical_flags():
    """Finding: v1.1 reported a single-step FPR (0.1556 at step 65), failing a 0.15 limit by chance."""
    tele = srv.engine.step(65)
    out = cc.run_simulation(cc.SimConfig(**{**BASE, "steps": 65}))
    w = srv.engine.detection_window_steps
    flagged = out["flagged"][65 - w : 65]
    expected_fpr = float(np.mean(flagged[:, out["is_regular"]]))
    expected_tpr = float(np.mean(flagged[:, out["is_cartel"]]))
    assert tele.adversarial_guards.detection_fpr == round(expected_fpr, 4)
    assert tele.adversarial_guards.detection_tpr == round(expected_tpr, 4)
    assert tele.adversarial_guards.detection_fpr_step == round(float(np.mean(out["flagged"][64, out["is_regular"]])), 4)


def test_revert_conserves_the_ledger():
    """Finding: v1.1 revert refunded the full payment, re-creating ~87 units of money."""
    eng = srv.engine
    eng.step(5)
    tx = eng.pending_transactions()[-1]
    S0, W0, F0 = eng.st.S, float(eng.st.wealth.sum()), eng.st.voucher_fund
    r0 = float(eng.st.reserves[tx.agent_id])

    rc = eng.revert_staged_transaction(tx.tx_id)

    assert eng.st.S - S0 == pytest.approx(tx.surplus_units, abs=1e-9)
    assert r0 - eng.st.reserves[tx.agent_id] == pytest.approx(tx.surplus_units, abs=1e-9)
    assert float(eng.st.wealth.sum()) - W0 == pytest.approx(tx.surplus_units * eng.cfg.p_min, abs=1e-9)
    assert eng.st.voucher_fund == F0
    assert rc.refunded_amount + rc.non_refundable_rent == pytest.approx(tx.payment_amount, abs=1e-9)
    assert rc.non_refundable_rent > 0.0


def test_revert_refused_when_draw_already_consumed():
    eng = srv.engine
    eng.step(5)
    tx = eng.pending_transactions()[-1]
    eng.st.reserves[tx.agent_id] = 0.0
    with pytest.raises(srv.TxConflict):
        eng.revert_staged_transaction(tx.tx_id)


def test_staging_window_is_in_steps_and_expires():
    """Finding: v1.1 used a 15 s wall-clock window, so 200-step batches never expired."""
    eng = srv.engine
    eng.step(1)
    tx = eng.pending_transactions()[-1]
    eng.step(eng.staging_window_steps)          # still inside the window
    assert tx.tx_id in {p.tx_id for p in eng.pending_transactions()}
    eng.step(1)                                  # now past it
    assert tx.tx_id not in {p.tx_id for p in eng.pending_transactions()}
    assert eng.staging_queue[tx.tx_id].status == "SETTLED"
    with pytest.raises(srv.TxConflict):
        eng.revert_staged_transaction(tx.tx_id)


def test_expired_pending_draw_returns_expired():
    eng = srv.engine
    eng.step(1)
    tx = eng.pending_transactions()[-1]
    # Advance the model without sweeping the queue, to exercise the revert-time expiry check
    for _ in range(eng.staging_window_steps + 1):
        cc.step_commons(eng.st, eng.cfg)
    with pytest.raises(srv.TxExpired):
        eng.revert_staged_transaction(tx.tx_id)


def test_staging_queue_is_bounded():
    eng = srv.GovernanceEngine(cc.SimConfig(**BASE), max_queue=10)
    eng.step(120)
    assert len(eng.staging_queue) <= 10


def test_throttle_halves_harvest_and_viability_readout_matches():
    """Finding: v1.1 reported 2.16 while the throttled ratio was 1.08."""
    eng = srv.engine
    eng.apply_circuit_breaker(cmd("THROTTLE_EXTERNAL_ACTUATION", "METABOLIC_DEFICIT"))
    S_before = eng.st.S
    eng.step(1)
    assert eng.last_rec["R"] == pytest.approx(0.5 * eng.cfg.harvest_cap_ratio * S_before)
    tele = eng.get_telemetry()
    expected = 0.5 * eng.cfg.harvest_cap_ratio * eng.st.S / (eng.cfg.n_agents * eng.cfg.reserve_decay)
    assert tele.commons_metrics.metabolic_viability_ratio == round(expected, 4)


def test_controls_stack_and_restore_normal_undoes_them():
    srv.engine.reset(cc.SimConfig(**{**BASE, "enable_concentration_limit": False, "enable_corr_diagnostic": False}))
    eng = srv.engine
    eng.apply_circuit_breaker(cmd("CAP_COMPOSITE_SURPLUS"))
    rc = eng.apply_circuit_breaker(cmd("THROTTLE_EXTERNAL_ACTUATION"))
    assert rc.current_state == srv.CircuitBreakerState.THROTTLED
    assert set(rc.active_controls) == {"CAPPED", "THROTTLED"}
    assert eng.cfg.enable_concentration_limit and eng.cfg.enable_corr_diagnostic

    rc = eng.apply_circuit_breaker(cmd("RESTORE_NORMAL", "MANUAL_RESTORE"))
    assert rc.current_state == srv.CircuitBreakerState.NORMAL
    assert rc.active_controls == []
    assert not eng.cfg.enable_concentration_limit and not eng.cfg.enable_corr_diagnostic


def test_cap_does_not_mutate_callers_config():
    cfg = cc.SimConfig(**{**BASE, "enable_corr_diagnostic": False})
    srv.engine.reset(cfg)
    srv.engine.apply_circuit_breaker(cmd("CAP_COMPOSITE_SURPLUS"))
    assert cfg.enable_corr_diagnostic is False


def test_receivership_ends_on_handback():
    eng = srv.engine
    eng.apply_circuit_breaker(cmd("INITIATE_RECEIVERSHIP_HANDOFF", standby_receiver_id="standby-trustee-01"))
    assert eng.circuit_state() == srv.CircuitBreakerState.RECEIVERSHIP_ACTIVE
    assert eng.get_telemetry().entity_id == "sys-orch-alpha-09"
    rc = eng.apply_circuit_breaker(cmd("INITIATE_RECEIVERSHIP_HANDOFF", standby_receiver_id="sys-orch-alpha-09"))
    assert rc.current_state == srv.CircuitBreakerState.NORMAL


@pytest.mark.parametrize("action", ["FREEZE_OPEN_MARKET", "FREEZE_STAGING_QUEUE"])
def test_freeze_stops_open_market_only(action):
    eng = srv.engine
    eng.apply_circuit_breaker(cmd(action))
    eng.step(3)
    assert eng.circuit_state() == srv.CircuitBreakerState.FROZEN
    assert eng.pending_transactions() == []                 # no surplus draws were made
    assert float(np.sum(eng.last_rec["surplus_alloc"])) == 0.0
    assert eng.last_rec["ess_extraction"] > 0.0             # priority access still runs


def test_unverified_fields_are_not_asserted():
    tele = srv.engine.step(1)
    assert tele.escrow_verified is True
    assert tele.parent_lineage_token.startswith("hmac-sha256:entity:")
    assert tele.latency_metrics.hitl_override_intact is None
    assert set(tele.placeholder_fields) == {"compliance_tier", "hitl_override_intact"}


def test_concurrent_steps_are_serialized():
    """Finding: v1.1 shared one engine across threads with no lock."""
    eng = srv.engine
    threads = [threading.Thread(target=eng.step, args=(10,)) for _ in range(8)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    out = cc.run_simulation(cc.SimConfig(**{**BASE, "steps": 80}))
    _assert_same_state(eng, out, 80)


def test_collusion_detected_without_size_signal():
    """Finding: TPR=1.0 in the default case comes from the size limit (20x wealth), not collusion.
    Here the cartel has ordinary wealth and the size limit is off: only the correlation detector can see it."""
    srv.engine.reset(cc.SimConfig(**{**BASE, "evasion_mode": "sync", "cartel_wealth_mult": 1.0,
                                    "cartel_income_mult": 1.0, "enable_concentration_limit": False}))
    tele = srv.engine.step(100)
    g = tele.adversarial_guards
    assert g.detection_tpr >= 0.9
    assert g.detection_tpr > 5.0 * g.detection_fpr


def test_detector_false_alarms_settle_after_warmup():
    """Characterization: with no cartel, the correlation detector false-alarms heavily in its first
    ~20 active steps (all agents start with identical reserves, so their bids move together):
    about 18% on average across seeds, above 20% for roughly half of them. It settles to ~5%.
    The no-cartel acceptance test above (seed 7, step 30) sits inside the warm-up, so it passes
    for that seed but not for every seed. This test pins the steady-state rate instead."""
    late = []
    for seed in range(10):
        out = cc.run_simulation(cc.SimConfig(seed=seed, enable_priority_access=True, enable_emergency_vouchers=True,
                                             enable_concentration_limit=True, enable_corr_diagnostic=True))
        late.append(float(np.mean(out["flagged"][100:])))
    assert np.mean(late) <= 0.08


# ===========================================================================
# C. HTTP status codes for the new behaviour
# ===========================================================================

def test_http_revert_expired_is_410_or_409(client):
    client.post("/v1/simulation/step", json={"steps": 1})
    tx_id = client.get("/v1/governance/staging").json()[-1]["tx_id"]
    for _ in range(srv.engine.staging_window_steps + 1):
        cc.step_commons(srv.engine.st, srv.engine.cfg)
    assert client.post(f"/v1/governance/staging/{tx_id}/revert").status_code == 410
    assert client.post(f"/v1/governance/staging/{tx_id}/revert").status_code == 409


def test_http_restore_normal_and_reset_with_cartel_wealth(client):
    client.post("/v1/governance/circuit-breaker",
                json={"action": "THROTTLE_EXTERNAL_ACTUATION", "reason_code": "METABOLIC_DEFICIT"})
    r = client.post("/v1/governance/circuit-breaker",
                    json={"action": "RESTORE_NORMAL", "reason_code": "MANUAL_RESTORE"})
    assert r.status_code == 202 and r.json()["current_state"] == "NORMAL"
    r = client.post("/v1/simulation/reset", json={"cartel_wealth_mult": 1.0, "cartel_income_mult": 1.0})
    assert r.status_code == 200
    assert srv.engine.cfg.cartel_wealth_mult == 1.0


def test_v2_5_automatic_scarcity_triage_in_server():
    """Verify automatic scarcity triage engages in EC-TAS v1.3 when R < N*c."""
    srv.engine.reset(cc.SimConfig(S_init=300.0, shock_prob=0.0, enable_priority_access=True, enable_scarcity_triage=True))
    tele = srv.engine.step(1)
    assert tele.commons_metrics.scarcity_triage_active is True
    assert tele.commons_metrics.priority_access_share == 1.0 or srv.engine.last_rec["ess_extraction"] == pytest.approx(60.0)
    assert srv.engine.pending_transactions() == []


def test_v2_5_threshold_game_evasion_in_server():
    """Verify adaptive threshold-gaming cartel runs cleanly through EC-TAS v1.3."""
    srv.engine.reset(cc.SimConfig(**{**BASE, "evasion_mode": "threshold_game"}))
    tele = srv.engine.step(75)
    assert tele.commons_metrics.deprivation_incidence == 0.0
    assert tele.adversarial_guards.detection_tpr < 0.85


# ===========================================================================
# D. EC-TAS v1.4 & V2.6 tests: Live Lineage, Procreative Escrow & Capture
# ===========================================================================

def test_v1_4_lineage_token_and_escrowed_registration_engine():
    eng = srv.engine
    tok = eng.issue_lineage_token(45)
    assert tok.agent_id == 45 and tok.lineage_root == 45
    assert tok.lineage_token.startswith("hmac-sha256:p45:r45:")

    # Forged token rejected
    with pytest.raises(srv.LineageVerificationError):
        eng.register_agent(srv.AgentRegistrationRequest(
            parent_id=45,
            parent_lineage_token="hmac-sha256:p45:r45:00000000000000000000000000000000",
        ))

    # Valid escrowed fork
    w_before = float(eng.st.wealth[45])
    rec = eng.register_agent(srv.AgentRegistrationRequest(
        parent_id=45,
        parent_lineage_token=tok.lineage_token,
        deposit_escrow=True,
        wealth_transfer=100.0,
    ))
    assert rec.status == "ACTIVATED_ESCROWED"
    assert rec.escrow_verified is True
    assert rec.escrow_deposited == 75.0
    assert rec.agent_id == 50 and rec.lineage_root == 45
    assert float(eng.st.wealth[45]) == pytest.approx(w_before - 175.0)

    # Child token verifies under the same lineage_root
    ok, root = eng.verify_lineage_token(rec.child_lineage_token, 50)
    assert ok and root == 45

    # Stepping draws down escrow balance
    snap = eng.step(1)
    assert snap.commons_metrics.active_forks == 1
    assert snap.commons_metrics.escrow_balance_total < 75.0
    assert snap.escrow_verified is True


def test_v1_4_unescrowed_hibernation_and_no_pa_modes_engine():
    eng = srv.engine
    tok = eng.issue_lineage_token(45).lineage_token

    # Default hibernate_unescrowed_forks=True
    rec_hib = eng.register_agent(srv.AgentRegistrationRequest(
        parent_id=45, parent_lineage_token=tok, deposit_escrow=False,
    ))
    assert rec_hib.status == "HIBERNATED_UNESCROWED"
    assert rec_hib.agent_id is None
    assert rec_hib.parent_penalty_levied == 25.0
    assert eng.get_telemetry().commons_metrics.hibernated_forks == 1

    # Non-hibernating unescrowed fork loses Priority Access & flips escrow_verified
    eng.cfg.hibernate_unescrowed_forks = False
    rec_nopa = eng.register_agent(srv.AgentRegistrationRequest(
        parent_id=45, parent_lineage_token=tok, deposit_escrow=False,
    ))
    assert rec_nopa.status == "ACTIVATED_UNESCROWED_NO_PA"
    assert rec_nopa.escrow_verified is False
    assert eng.get_telemetry().escrow_verified is False


def test_v1_4_capacity_gate_blocks_when_stock_low():
    eng = srv.engine
    eng.cfg.escrow_capacity_gate = True
    eng.st.S = 100.0  # R = 20 < 51 * 1.5
    tok = eng.issue_lineage_token(45).lineage_token
    rec = eng.register_agent(srv.AgentRegistrationRequest(
        parent_id=45, parent_lineage_token=tok, deposit_escrow=True,
    ))
    assert rec.status == "BLOCKED_CAPACITY"
    assert rec.agent_id is None


def test_v2_6_governance_capture_triggers_receivership_in_server():
    srv.engine.reset(cc.SimConfig(
        **BASE,
        capture_mode="combined",
        capture_start_step=100,
        enable_capture_audit=True,
        audit_detection_delay=5,
    ))
    tele = srv.engine.step(110)
    assert tele.circuit_state == srv.CircuitBreakerState.RECEIVERSHIP_ACTIVE
    assert "RECEIVERSHIP_ACTIVE" in tele.active_controls
    assert tele.adversarial_guards.detection_tpr_step == 1.0


def test_http_v1_4_lineage_and_register_endpoints(client):
    r_tok = client.get("/v1/agents/45/lineage-token")
    assert r_tok.status_code == 200
    tok = r_tok.json()["lineage_token"]

    # Forged token -> 403
    r_bad = client.post("/v1/agents/register", json={
        "parent_id": 45,
        "parent_lineage_token": "hmac-sha256:p45:r45:deadbeefdeadbeefdeadbeefdeadbeef",
    })
    assert r_bad.status_code == 403

    # Missing agent -> 404
    assert client.get("/v1/agents/999/lineage-token").status_code == 404

    # Valid escrowed registration -> 201
    r_ok = client.post("/v1/agents/register", json={
        "parent_id": 45,
        "parent_lineage_token": tok,
        "deposit_escrow": True,
        "wealth_transfer": 50.0,
    })
    assert r_ok.status_code == 201
    body = r_ok.json()
    assert body["status"] == "ACTIVATED_ESCROWED"
    assert body["escrow_verified"] is True
    assert body["agent_id"] == 50


# ===========================================================================
# E. EC-TAS v1.5 & V2.7 tests: Relational Impact (Harm) Audit
# ===========================================================================

def test_v2_7_harm_audit_catches_split_cartel_in_server():
    srv.engine.reset(cc.SimConfig(
        seed=1, cartel_mode="bid_spike", evasion_mode="phase_lag", n_cartel=25,
        cartel_wealth_mult=4.0, cartel_income_mult=3.6,
        enable_priority_access=True, enable_concentration_limit=True,
        enable_corr_diagnostic=True, enable_harm_audit=True, harm_mult=1.25,
    ))
    tele = srv.engine.step(90)
    assert tele.adversarial_guards.harm_audit_tripped is True
    assert tele.adversarial_guards.detection_tpr == 1.0
    assert tele.commons_metrics.deprivation_incidence == 0.0
