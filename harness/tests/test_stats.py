import numpy as np
import pytest

from familiar_eval import stats


def test_interval_contains_the_mean_and_shrinks_with_more_cases():
    rng = np.random.default_rng(0)
    small, big = stats.estimate(rng.normal(0.5, 0.3, 30)), stats.estimate(rng.normal(0.5, 0.3, 1000))
    assert small.low < small.mean < small.high
    assert (big.high - big.low) < (small.high - small.low) / 3


def test_clusters_widen_the_interval():
    """30 conversations of 3 turns that each go entirely right or entirely wrong are 30 observations, not 90."""
    rng = np.random.default_rng(1)
    per = rng.integers(0, 2, 30).astype(float)
    turns = np.repeat(per, 3)
    naive = stats.estimate(turns)
    clustered = stats.estimate(turns, [f"c{i // 3}" for i in range(90)])
    assert clustered.clusters == 30 and naive.clusters == 90
    assert (clustered.high - clustered.low) > 1.4 * (naive.high - naive.low)
    assert clustered.se > 1.4 * naive.se


def test_no_change_is_usually_cant_tell():
    """Calibration: two identical systems, noise only. A 95% interval should exclude zero about 5% of the time."""
    rng = np.random.default_rng(2)
    wrong = 0
    for i in range(200):
        base = rng.random(60)
        other = np.clip(base + rng.normal(0, 0.1, 60), 0, 1)
        d = stats.paired(base, other, rounds=400, seed=i)
        wrong += d.low > 0 or d.high < 0
    assert wrong / 200 < 0.12


def test_a_real_gain_is_found():
    rng = np.random.default_rng(3)
    base = rng.random(100) * 0.6
    d = stats.paired(base, base + 0.1)
    assert stats.verdict(d).label == "better"
    assert stats.verdict(stats.paired(base + 0.1, base)).label == "worse"


def test_pairing_beats_ignoring_it():
    """Cases differ a lot in difficulty; a steady +0.05 is clear when paired and invisible when not."""
    rng = np.random.default_rng(4)
    hard = rng.random(80)
    paired = stats.paired(hard, hard + 0.05 + rng.normal(0, 0.01, 80))
    assert paired.low > 0
    unpaired_se = np.sqrt(np.var(hard) / 80 * 2)
    assert paired.se < unpaired_se / 5


def test_one_case_moving_in_a_hundred_is_not_news():
    base = np.ones(100)
    after = base.copy()
    after[0] = 0.5
    v = stats.verdict(stats.paired(base, after))
    assert v.label == "can't tell" and "can only detect" in v.note


def test_power_note_and_empty_input():
    v = stats.verdict(stats.paired(np.zeros(20), np.zeros(20) + np.r_[np.ones(2), np.zeros(18)] * 0.1))
    assert v.label == "can't tell" and v.delta.mde > 0
    assert stats.verdict(stats.estimate([])).label == "can't tell"


def test_mde_is_about_2_8_standard_errors():
    e = stats.estimate(np.random.default_rng(5).random(50))
    assert e.mde == pytest.approx(2.8 * e.se)
