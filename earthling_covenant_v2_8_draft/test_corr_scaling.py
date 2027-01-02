import numpy as np
import pytest
from covenant_commons_v2_8_draft import SimConfig, detect_correlated_cluster, population_threshold, run_simulation

def test_off_by_default():
    assert SimConfig().corr_scale_with_n is False

def test_unchanged_at_reference_size():
    kw = dict(steps=120, seed=3, cartel_mode="bid_spike", enable_corr_diagnostic=True)
    a, b = (run_simulation(SimConfig(corr_scale_with_n=f, **kw)) for f in (False, True))
    assert np.array_equal(a["flagged"], b["flagged"]) and np.array_equal(a["reserves"], b["reserves"])

def test_threshold_rises_and_never_loosens():
    v = [population_threshold(0.85, 10, n, 50) for n in (10, 50, 200, 800, 2000, 100000)]
    assert v[0] == v[1] == 0.85 and v[1] < v[2] < v[3] < v[4] < v[5] < 1

def rate(n, fixed):
    rng = np.random.default_rng(7)
    return np.mean([detect_correlated_cluster(rng.normal(size=(10, n)), 10, 10, 0.85, 50 if fixed else None).mean()
                    for _ in range(40)])

def test_false_flags_stay_flat():
    assert all(0.03 < rate(n, True) < 0.06 for n in (50, 200, 800, 2000))

def test_old_rule_shows_the_problem():
    assert rate(2000, False) > 0.7

def test_synchronized_pair_still_caught():
    rng = np.random.default_rng(1)
    w = rng.normal(size=(10, 2000)); w[:, 1] = w[:, 0] + rng.normal(0, 0.01, 10)
    assert detect_correlated_cluster(w, 10, 10, 0.85, 50)[:2].all()

@pytest.mark.parametrize("bad", [-1.0, 1.0, 1.5, float("nan")])
def test_impossible_threshold_is_refused(bad):
    with pytest.raises(ValueError):
        population_threshold(bad, 10, 200, 50)


# Median subtraction and audit-only

CARTEL = dict(seed=3, cartel_mode="bid_spike", evasion_mode="sync", n_cartel=5, enable_priority_access=True,
              enable_corr_diagnostic=True, corr_scale_with_n=True)


def test_both_new_options_are_off_by_default():
    assert SimConfig().corr_subtract_median is False and SimConfig().corr_audit_only is False


def test_no_referrals_unless_audit_only():
    assert not run_simulation(SimConfig(steps=120, **CARTEL))["audit_referral"].any()


def test_audit_only_refers_without_any_penalty():
    out = run_simulation(SimConfig(steps=120, corr_audit_only=True, **CARTEL))
    assert out["audit_referral"][65:, out["is_cartel"]].all()
    assert not out["flagged"].any() and out["surcharges"].sum() == 0


def test_audit_only_changes_nothing_else_in_the_economy():
    on = run_simulation(SimConfig(steps=120, corr_audit_only=True, **CARTEL))
    off = run_simulation(SimConfig(steps=120, **{**CARTEL, "enable_corr_diagnostic": False}))
    for key in ("S", "price", "payments", "reserves", "wealth"):
        assert np.array_equal(on[key], off[key]), key


def test_other_safeguards_still_penalize():
    out = run_simulation(SimConfig(steps=120, corr_audit_only=True, enable_concentration_limit=True, **CARTEL))
    assert out["flagged"][65:, out["is_cartel"]].all()
    assert out["surcharges"][65:, out["is_cartel"]].sum() > 0


def test_deleting_a_referral_still_sets_off_the_watchdog():
    # Only the correlation check is on, so a deleted referral is the only thing there is to notice.
    kw = dict(steps=130, corr_audit_only=True, capture_mode="flag_suppression", capture_start_step=100, **CARTEL)
    unwatched = run_simulation(SimConfig(**kw))
    assert not unwatched["audit_referral"][100:, unwatched["is_cartel"]].any()
    watched = run_simulation(SimConfig(enable_capture_audit=True, audit_detection_delay=5, **kw))
    assert int(watched["receivership_step"]) == 104
    assert watched["audit_referral"][106:, watched["is_cartel"]].all()


def test_median_removes_a_shared_reaction():
    rng = np.random.default_rng(2)
    w = 2 * rng.normal(size=(10, 1)) + rng.normal(size=(10, 400))
    assert detect_correlated_cluster(w, 10, 10, 0.85, 50).mean() > 0.5
    assert detect_correlated_cluster(w, 10, 10, 0.85, 50, True).mean() < 0.1


def test_constant_bidders_are_not_matched_through_the_median():
    w = np.random.default_rng(4).normal(size=(10, 60))
    w[:, :20] = 0.5
    assert not detect_correlated_cluster(w, 10, 10, 0.85, 50, True)[:20].any()


def test_known_limit_a_majority_cartel_turns_the_median_around():
    """Documents a weakness. If this test ever fails, the README's warning needs updating."""
    rng = np.random.default_rng(5)
    w = rng.normal(0, 0.2, size=(10, 200))      # honest bids vary less than the cartel's, as in the simulation
    w[:, :120] = rng.normal(size=(10, 1)) + rng.normal(0, 0.02, (10, 120))
    raw = detect_correlated_cluster(w, 10, 10, 0.85, 50)
    med = detect_correlated_cluster(w, 10, 10, 0.85, 50, True)
    assert raw[:120].all() and raw[120:].mean() < 0.1
    assert med[:120].mean() < 0.5 and med[120:].mean() > 0.8


# Group alert

GROUP = dict(CARTEL, corr_audit_only=True, corr_group_alert=True)


def test_group_alert_is_off_by_default_and_silent_when_off():
    assert SimConfig().corr_group_alert is False
    out = run_simulation(SimConfig(steps=120, **{**CARTEL, "n_cartel": 28}, corr_audit_only=True))
    assert not out["group_alert"].any() and not out["raw_only"].any() and not out["med_only"].any()


@pytest.mark.parametrize("bad", [dict(corr_audit_only=False), dict(enable_corr_diagnostic=False),
                                 dict(corr_alert_share=0.0), dict(corr_alert_share=1.1),
                                 dict(corr_alert_share=float("nan"))])
def test_unsafe_group_alert_settings_are_refused(bad):
    with pytest.raises(ValueError):
        run_simulation(SimConfig(steps=5, **{**GROUP, **bad}))


@pytest.mark.parametrize("median_first", [False, True])
def test_majority_cartel_raises_one_alert_and_names_nobody(median_first):
    out = run_simulation(SimConfig(steps=120, **{**GROUP, "n_cartel": 28}, corr_subtract_median=median_first))
    p = slice(65, None)
    assert out["group_alert"][p].mean() > 0.95
    assert not out["audit_referral"][out["group_alert"].astype(bool)].any()
    assert not out["flagged"].any() and out["surcharges"].sum() == 0


def test_alert_uses_who_is_matched_not_how_many():
    out = run_simulation(SimConfig(steps=120, **{**GROUP, "n_cartel": 28}))
    raw, med = out["corr_raw"][65:], out["corr_median"][65:]
    totals_apart = np.abs(raw.mean(1) - med.mean(1))
    assert np.median(totals_apart) < 0.25 < 0.8 < np.median((raw != med).mean(1))
    assert np.array_equal(out["raw_only"][65:], (raw & ~med).sum(1))
    assert np.array_equal(out["med_only"][65:], (med & ~raw).sum(1))


def test_small_cartel_is_still_referred_by_name():
    out = run_simulation(SimConfig(steps=120, **GROUP))
    assert not out["group_alert"][20:].any()
    assert out["audit_referral"][65:, out["is_cartel"]].all()


def test_group_alert_changes_nothing_in_the_economy():
    kw = {**GROUP, "n_cartel": 28}
    on = run_simulation(SimConfig(steps=120, **kw))
    off = run_simulation(SimConfig(steps=120, **{**kw, "corr_group_alert": False, "enable_corr_diagnostic": False}))
    for key in ("S", "price", "payments", "reserves", "wealth"):
        assert np.array_equal(on[key], off[key]), key


def test_deleting_a_group_alert_sets_off_the_watchdog():
    # Individual referrals are already empty on alert steps, so the missing alert is the only thing to notice.
    kw = dict(GROUP, steps=130, n_cartel=28, capture_mode="flag_suppression", capture_start_step=100)
    unwatched = run_simulation(SimConfig(**kw))
    assert unwatched["group_alert"][65:100].all()
    assert not unwatched["group_alert"][100:].any() and not unwatched["audit_referral"][100:].any()
    watched = run_simulation(SimConfig(enable_capture_audit=True, audit_detection_delay=5, **kw))
    assert int(watched["receivership_step"]) == 104
    assert watched["group_alert"][106:].all()


def test_identical_starting_reserves_raise_a_brief_honest_alert():
    """Everyone starts alike, so honest bids move together at first. The alert should say so, then stop."""
    out = run_simulation(SimConfig(steps=120, seed=3, enable_priority_access=True, enable_corr_diagnostic=True,
                                   corr_scale_with_n=True, corr_audit_only=True, corr_group_alert=True))
    assert out["group_alert"][10:13].all() and not out["group_alert"][20:].any()
    assert not out["audit_referral"][10:13].any()
    assert out["raw_only"][10:13].min() > 10 * max(out["med_only"][10:13].max(), 1)
