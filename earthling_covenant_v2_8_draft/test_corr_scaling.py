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
