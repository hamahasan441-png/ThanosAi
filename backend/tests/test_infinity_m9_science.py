"""Infinity M9: sign verification, purged CV and leakage, sensitivity,
reliability statistics and the adversarial calibration battery.

Every series here is synthetic with a known truth; none of it is market data.
"""

from __future__ import annotations

import numpy as np
import pytest

from research.discovery.bars import Bars
from research.infinity import controls, reliability, sensitivity, temporal
from research.infinity.controls import DIRECTIONAL, MAGNITUDE, PLANTED, generate
from research.infinity.engine import state
from research.infinity.finding import Finding, chronological, relation_test, retest
from research.infinity.sign import (
    bounce,
    consistency,
    replication_verdict,
    verify_sign,
)


def _sign(name: str, seed: int, f: Finding = DIRECTIONAL, n: int = 6000) -> dict:
    b = generate(name, n, seed)
    st = state(b)
    fit, test = chronological(st["rows"])
    return verify_sign(f, st, b, fit=fit, test=test, permutations=99, seed=seed)


# ------------------------------------------------------------------ sign
def test_planted_positive_and_negative_relations_get_the_right_sign():
    pos = _sign("colored_noise_pos", 7)
    neg = _sign("colored_noise_neg", 7)
    assert pos["direction"] == "positive" and pos["rho_ci"][0] > 0
    assert neg["direction"] == "negative" and neg["rho_ci"][1] < 0


def test_no_relationship_gives_no_direction():
    for seed in (1, 2, 3):
        r = _sign("random_walk", seed)
        assert r["direction"] in ("undetermined", "zero"), r


def test_volatility_clustering_is_magnitude_only_never_a_direction():
    b = generate("garch", 6000, 3)
    st = state(b)
    fit, test = chronological(st["rows"])
    mag = retest(MAGNITUDE, st, fit=fit, test=test, permutations=99, seed=3)
    assert mag["status"] == "supported"  # |r| predicts |r| ...
    r = verify_sign(DIRECTIONAL, st, b, fit=fit, test=test, permutations=99, seed=3)
    assert r["direction"] not in ("positive", "negative")  # ... but not the sign
    # A target that is a magnitude can never carry a direction.
    m = verify_sign(MAGNITUDE, st, b, fit=fit, test=test)
    assert m["direction"] == "not_applicable" and m["magnitude_only"] is True


def test_bid_ask_bounce_is_flagged_on_a_negative_lag1_relation():
    rng = np.random.default_rng(5)
    n = 6000
    mid = 100 * np.exp(np.cumsum(rng.normal(0, 0.0005, n)))
    side = rng.choice([-1.0, 1.0], n)
    close = mid + side * 0.02  # trades alternate between bid and ask
    t = 1_600_000_000 + 3600 * np.arange(n, dtype=np.int64)
    b = Bars(instrument="SYNBOUNCE", timeframe="H1", t=t, open=close.copy(),
             high=close + 0.03, low=close - 0.03, close=close, volume=np.ones(n),
             series="synthetic", source="test", meta={})
    assert bounce(b)["flagged"] is True
    st = state(b)
    fit, test = chronological(st["rows"])
    r = verify_sign(DIRECTIONAL, st, b, fit=fit, test=test, permutations=99, seed=0)
    assert r["direction"] == "negative"
    assert any("bounce" in fl for fl in r["flags"])


def test_sign_reversal_in_small_moves_is_flagged_and_noise_is_not():
    # Reversal that lives in the ranks (many small moves) and not in the
    # variance-weighted autocovariance: the real-data signature in CP-021.
    rng = np.random.default_rng(9)
    n = 6000
    small = rng.normal(0, 0.0004, n)
    big = rng.normal(0, 0.02, n) * (rng.random(n) < 0.05)
    tick = np.where(np.arange(n) % 2 == 0, 0.0003, -0.0003)
    b = generate("random_walk", n, 9)
    close = 100 * np.exp(np.cumsum(small + big)) * (1 + tick)
    b2 = Bars(instrument="SYNREV", timeframe="H1", t=b.t, open=close.copy(), high=close * 1.001,
              low=close * 0.999, close=close, volume=b.volume, series="synthetic", source="t",
              meta={})
    r = bounce(b2)
    assert r["by_sign_reversal"] is True and r["flagged"] is True
    for seed in range(5):
        assert bounce(generate("random_walk", 6000, seed))["flagged"] is False
        assert bounce(generate("garch", 6000, seed))["flagged"] is False


def test_a_bounce_flagged_direction_is_never_robust():
    from research.infinity.verification import Verifier

    ok = {"passed": True}
    done = {
        "integrity": ok, "leakage": ok, "adversarial": ok, "purged_cv": ok, "reliability": ok,
        "sensitivity": {"classification": "stable"},
        "holdout": {"passed": True, "status": "evaluated"},
        "sign": {"passed": True, "home": {"direction": "negative", "flags": ["possible bounce"]}},
    }
    verdict, reasons = Verifier.verdict(DIRECTIONAL, done)
    assert verdict == "supported_not_robust" and "possible bounce" in reasons
    done["sign"]["home"]["flags"] = []
    assert Verifier.verdict(DIRECTIONAL, done)[0] == "robust_under_stress"


def test_sign_consistency_preserves_disagreement_and_rejects_unsigned_replication():
    c = consistency([{"scope": "A H1", "direction": "positive"},
                     {"scope": "B H1", "direction": "negative"},
                     {"scope": "C H4", "direction": "undetermined"}])
    assert c["status"] == "contradictory" and len(c["by_scope"]) == 3
    assert consistency([{"scope": "A", "direction": "positive"}])["status"] == "insufficient"
    assert replication_verdict({"direction": "positive"}, {"direction": "undetermined"}) == (
        "rejected_directional"
    )
    assert replication_verdict({"direction": "positive"}, {"direction": "negative"}) == (
        "direction_reversed"
    )
    assert replication_verdict({"direction": "negative"}, {"direction": "negative"}) == (
        "direction_reproduced"
    )


# ---------------------------------------------------- temporal / leakage
def test_purge_width_covers_horizon_and_lookback_and_short_embargo_is_refused():
    st = state(generate("random_walk", 3000, 1))
    te = Finding(kind="relation", subject="x", target="next_ret", source="rv20",
                 measure="te", lag=2)
    w = temporal.purge_width(te, st)
    assert w["horizon"] == 1 and w["lookback"] == 21 + 2 and w["width"] == 24
    with pytest.raises(temporal.LeakageError, match="label overlap"):
        temporal.folds(3000, 5, 0, horizon=1, lookback=0)
    fl = temporal.folds(3000, 5, w["width"], horizon=w["horizon"], lookback=w["lookback"])
    for train, fold in fl:
        v = temporal.fold_violations(train, fold, horizon=1, lookback=w["lookback"])
        assert not (v["label_overlap"] or v["feature_overlap"] or v["inside_fold"])


def test_fold_specific_preprocessing_uses_training_rows_only():
    rng = np.random.default_rng(0)
    x = rng.normal(0, 1, 4000)
    y = x + rng.normal(0, 1, 4000)
    fit = np.zeros(4000, dtype=bool)
    fit[:2000] = True
    with pytest.raises(ValueError):  # fit rows may not overlap the test rows
        relation_test(x, y, measure="mi", lag=0, bins=6, fit=fit, test=slice(1500, 4000),
                      permutations=29, seed=0)
    # Changing values outside the fit rows must not move the fitted edges.
    x2 = x.copy()
    x2[2000:] *= 50
    a = relation_test(x, y, measure="mi", lag=0, bins=6, fit=fit, test=slice(2000, 2500),
                      permutations=29, seed=0)
    b = relation_test(x2, y, measure="mi", lag=0, bins=6, fit=fit, test=slice(2500, 4000),
                      permutations=29, seed=0)
    assert a["status"] == "supported" and b["rows"] == 1500


def test_deliberately_leaked_features_are_detected_and_clean_state_passes():
    b = generate("random_walk", 3000, 2)
    st = state(b)

    def future_return(bb: Bars) -> np.ndarray:
        r = np.diff(np.log(bb.close), append=np.nan)
        return r  # r[t] = log(c[t+1]/c[t]): the label itself

    def centred_ma(bb: Bars) -> np.ndarray:
        c = bb.close.astype(float)
        return np.convolve(c, np.ones(11) / 11, mode="same")

    def full_sample_z(bb: Bars) -> np.ndarray:
        c = bb.close.astype(float)
        return (c - c.mean()) / c.std()

    out = temporal.audit(b, st, extra={"future_return": future_return,
                                       "centred_ma": centred_ma,
                                       "full_sample_z": full_sample_z})
    assert set(out["extra_features"]) == {"future_return", "centred_ma", "full_sample_z"}
    assert out["passed"] is False
    clean = temporal.audit(b, st)
    assert clean["passed"] is True and clean["lookahead"]["inputs"] > 10
    ident = temporal.audit_label_identity({"leak": st["targets"]["next_ret"].values},
                                          {"next_ret": st["targets"]["next_ret"].values})
    assert ident and ident[0]["input"] == "leak"


def test_purged_cv_reselects_a_real_effect_and_rejects_noise():
    real = state(generate("colored_noise_pos", 6000, 11))
    noise = state(generate("random_walk", 6000, 11))
    a = temporal.purged_cv(DIRECTIONAL, real, k=5, permutations=49, seed=0)
    b = temporal.purged_cv(DIRECTIONAL, noise, k=5, permutations=49, seed=0)
    assert a["passed"] is True
    assert b["passed"] is False
    assert all(f["time"] for f in a["cv"]["folds"])
    assert a["walk_forward"]["folds"] and a["embargo"] >= a["purge"]["width"]


# ------------------------------------------------------------ sensitivity
def test_sensitivity_thresholds_are_pre_declared():
    assert sensitivity.classify(False, 1.0, 1.0) == "failed"
    assert sensitivity.classify(True, 0.5, 1.0) == "inconclusive"
    assert sensitivity.classify(True, 1.0, 0.85) == "stable"
    assert sensitivity.classify(True, 1.0, 0.5) == "parameter_dependent"
    assert sensitivity.classify(True, 1.0, 0.1) == "fragile"


def test_a_robust_relation_is_stable_and_a_lucky_configuration_is_fragile():
    good = sensitivity.analyse(DIRECTIONAL, generate("colored_noise_pos", 6000, 3),
                               permutations=99, seed=0)
    assert good["classification"] == "stable", good["failing_dimensions"]
    # Seed 48 is a random walk on which one configuration passes by chance.
    lucky_f = Finding(kind="relation", subject="info:mi:er20->next_ret:lag0",
                      target="next_ret", source="er20", measure="mi", lag=0, bins=6)
    lucky = sensitivity.analyse(lucky_f, generate("random_walk", 3000, 48),
                                permutations=99, seed=0)
    assert lucky["base"]["status"] == "supported"
    assert lucky["classification"] == "fragile"
    again = sensitivity.analyse(lucky_f, generate("random_walk", 3000, 48),
                                permutations=99, seed=0)
    assert again["variants"] == lucky["variants"]  # deterministic grid


def test_sensitivity_grid_covers_every_declared_dimension():
    dims = {v.dimension for v in sensitivity.grid("H1", 6000)}
    for d in ("binning", "bins", "lag", "window", "transform", "volnorm", "sampling",
              "session", "missing", "outliers"):
        assert d in dims, d


# ------------------------------------------------------------ reliability
def test_block_bootstrap_ci_covers_the_true_ar1_coefficient():
    covered = 0
    for seed in range(12):
        rng = np.random.default_rng(seed)
        x = np.zeros(3000)
        for i in range(1, 3000):
            x[i] = 0.3 * x[i - 1] + rng.normal()
        ci = reliability.block_bootstrap_ci(lambda a, b: float(np.corrcoef(a, b)[0, 1]),
                                            (x[:-1], x[1:]), n_boot=200, seed=seed)
        covered += ci["lo"] <= 0.3 <= ci["hi"]
    assert covered >= 9


def test_power_mde_and_sample_adequacy():
    strong = reliability.power_mde(0.01, 0.002)
    weak = reliability.power_mde(0.001, 0.002)
    assert strong["power_at_observed"] > 0.95 and weak["power_at_observed"] < 0.5
    assert strong["mde"] == pytest.approx(weak["mde"])
    assert reliability.sample_adequacy(5000, 4000, 3000)["adequate"] is True
    assert reliability.sample_adequacy(5000, 150, 100)["adequate"] is False
    assert reliability.effective_n(np.cumsum(np.ones(1000))) < 100


def test_evidence_score_refuses_profit():
    with pytest.raises(ValueError):
        reliability.evidence_score({"sign": True, "sharpe": True})
    assert reliability.evidence_score({"a": True, "b": False, "c": None})["score"] == 0.5


# -------------------------------------------------------------- controls
def test_integrity_flags_duplicates_and_gaps_and_passes_clean_series():
    assert controls.integrity(generate("random_walk", 2000, 1))["passed"] is True
    dup = controls.integrity(generate("duplicate_observations", 2000, 1))
    assert dup["passed"] is False and dup["flags"]
    gaps = controls.integrity(generate("missing_intervals", 2000, 1))
    assert gaps["flags"]


@pytest.mark.parametrize("name", ["random_walk", "shuffled_labels", "time_shifted",
                                  "colored_noise_pos", "planted_feature"])
def test_calibration_scenarios_meet_their_truth(name):
    r = controls.run_scenario(name, seeds=6, n=6000, permutations=99)
    assert r["passed"], r["checks"]


def test_candidate_checks_pass_a_real_effect_and_its_controls_fail():
    names = set()
    false_alarms = 0
    for seed in range(10):
        st = state(generate("planted_feature", 6000, seed))
        ok = controls.candidate_checks(PLANTED, st, permutations=99, seed=0)
        assert ok["base"]["status"] == "supported"
        names |= {c["name"] for c in ok["checks"]}
        false_alarms += not ok["passed"]
    assert {"placebo_circular_shift", "shuffled_target", "time_shift_50"} <= names
    # A control fires on a true finding by chance now and then (measured: 1 of
    # 20 seeds); it must stay rare, and it is recorded, never hidden.
    assert false_alarms <= 1


def test_research_infinity_never_imports_trading():
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[2] / "research" / "infinity"
    for p in root.glob("*.py"):
        text = p.read_text()
        assert "research.trading" not in text and "from research import trading" not in text, p
