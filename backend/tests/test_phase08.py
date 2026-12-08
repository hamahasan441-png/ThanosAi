"""Phase 08: discovery and intelligence engine.

Synthetic series are used because they have known ground truth: a random
walk has no edge (nothing should survive) and a planted rule has one (it
should be found). They are labelled ``series="synthetic"`` everywhere.
"""

from __future__ import annotations

import lzma
import struct
import time
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.config.settings import Settings
from app.main import create_app
from research.discovery import (
    adversarial,
    causal,
    chart,
    data_quality,
    discovery,
    generation,
    portfolio,
    stats,
    visual,
)
from research.discovery.backtest import Costs, Simulator, run_backtest
from research.discovery.bars import Bars, align_closed, resample, synthetic_walk
from research.discovery.datasets import DatasetError, DatasetStore, decode_bi5_bars, parse_csv
from research.discovery.engine import AGENTS, STEPS, CycleConfig, DiscoveryEngine, Limits
from research.discovery.features import FEATURES, sma
from research.discovery.store import LivePromotionRefused, ResearchStore, StoreError
from research.discovery.strategy import StrategyError, fingerprint, validate

START = 1_704_067_200  # 2024-01-01 00:00 UTC, a Monday


def planted(n: int = 4000, seed: int = 5) -> Bars:
    """Random walk where three down bars are followed by a +1.5 sigma bar."""
    rng = np.random.default_rng(seed)
    rets = rng.normal(0, 0.002, n)
    for i in range(3, n):
        if rets[i - 1] < -0.0005 and rets[i - 2] < -0.0005 and rets[i - 3] < -0.0005:
            rets[i] += 0.003
    close = 100 * np.exp(np.cumsum(rets))
    op = np.r_[100.0, close[:-1]]
    return Bars(
        "SYN",
        "H1",
        START + 3600 * np.arange(n),
        op,
        np.maximum(op, close) * 1.0005,
        np.minimum(op, close) * 0.9995,
        close,
        rng.gamma(2, 500, n),
        source="test",
        series="synthetic",
    )


def bars_from(rows: list[tuple[float, float, float, float]], spread: float = 0.0) -> Bars:
    a = np.array(rows, dtype=float)
    n = len(a)
    return Bars(
        "SYN",
        "H1",
        START + 3600 * np.arange(n),
        a[:, 0],
        a[:, 1],
        a[:, 2],
        a[:, 3],
        np.ones(n),
        spread=np.full(n, spread),
        series="synthetic",
    )


# --- data quality ---------------------------------------------------------------


def test_clean_series_is_accepted() -> None:
    rep = data_quality.assess(synthetic_walk(500, seed=1))
    assert rep.accepted and rep.score >= 90


@pytest.mark.parametrize(
    "corrupt, code",
    [
        (lambda b: b.high.__setitem__(10, b.low[10] - 1), "invalid_ohlc"),
        (lambda b: b.t.__setitem__(20, b.t[19]), "duplicate_time"),
        (lambda b: b.t.__setitem__(30, b.t[28]), "non_monotonic_time"),
        (lambda b: b.close.__setitem__(40, np.nan), "non_finite"),
        (lambda b: b.spread.__setitem__(50, -1.0), "negative_spread"),
        (lambda b: setattr(b, "t", b.t * 1000), "implausible_time"),
        (lambda b: b.t.__setitem__(slice(60, None), b.t[60:] + 17), "misaligned_time"),
    ],
)
def test_corruption_is_detected_and_rejected(corrupt, code) -> None:
    b = synthetic_walk(500, seed=1)
    corrupt(b)
    rep = data_quality.assess(b)
    assert code in {i.code for i in rep.issues}
    assert not rep.accepted
    with pytest.raises(data_quality.DataRejected):
        data_quality.require_accepted(rep)


def test_missing_bars_flagged_but_weekend_is_not() -> None:
    b = synthetic_walk(24 * 14, seed=2, instrument="EURUSD")
    b.series = "historical"
    hour = (b.t // 3600) % 24
    wd = ((b.t // 86400) + 3) % 7  # 0 = Monday for epoch day counting
    weekend = ((wd == 4) & (hour >= 22)) | (wd == 5) | ((wd == 6) & (hour < 22))
    keep = ~weekend
    fx = b.slice(0, len(b))
    for name in ("t", "open", "high", "low", "close", "volume", "spread"):
        setattr(fx, name, getattr(b, name)[keep])
    rep = data_quality.assess(fx, spec=data_quality.InstrumentSpec("EURUSD", 1e-12))
    codes = {i.code: i for i in rep.issues}
    assert "market_closed_gaps" in codes and "missing_bars" not in codes
    holey = fx.slice(0, len(fx))
    drop = np.ones(len(fx), dtype=bool)
    drop[30:60] = False
    for name in ("t", "open", "high", "low", "close", "volume", "spread"):
        setattr(holey, name, getattr(fx, name)[drop])
    rep2 = data_quality.assess(holey, spec=data_quality.InstrumentSpec("EURUSD", 1e-12))
    assert any(i.code == "missing_bars" and i.count == 30 for i in rep2.issues)


def test_lookahead_check_passes_causal_features_and_catches_a_leak() -> None:
    b = synthetic_walk(800, seed=3)
    for name, fn in FEATURES.items():
        assert data_quality.check_lookahead(fn, b) == [], name

    def centred(bars: Bars) -> np.ndarray:  # uses 5 future bars
        return np.roll(sma(bars.close, 11), -5)

    assert data_quality.check_lookahead(centred, b)


def test_split_leakage_and_source_comparison() -> None:
    assert data_quality.check_split_leakage(np.arange(0, 100), np.arange(90, 200))
    assert not data_quality.check_split_leakage(np.arange(0, 100), np.arange(150, 200), embargo=20)
    a = synthetic_walk(300, seed=4)
    b = a.slice(0, len(a))
    b.close = a.close + 0.5
    cmp = data_quality.compare_sources(a, b, tick_size=0.01)
    assert cmp["median_close_diff_ticks"] == pytest.approx(50.0) and cmp["mismatch_fraction"] == 1.0


# --- datasets ---------------------------------------------------------------------


def test_dataset_versions_are_content_addressed_and_rejected_data_is_refused(
    tmp_path: Path,
) -> None:
    store = DatasetStore(tmp_path)
    b = synthetic_walk(400, seed=5)
    v1 = store.save("demo", b)
    assert store.save("demo", b).version == v1.version  # same content, same version
    loaded = store.load("demo", v1.version)
    assert loaded.content_hash() == b.content_hash()
    bad = synthetic_walk(400, seed=5)
    bad.high[7] = bad.low[7] - 1
    v2 = store.save("demo", bad)
    assert v2.version != v1.version and v2.manifest["accepted"] is False
    with pytest.raises(data_quality.DataRejected):
        store.load("demo", v2.version)
    h4 = store.derive_timeframe("demo", v1.version, "H4")
    assert store.lineage(h4.dataset_id, h4.version)[1]["dataset"] == f"demo@{v1.version}"


def test_tampered_dataset_fails_integrity(tmp_path: Path) -> None:
    store = DatasetStore(tmp_path)
    v = store.save("demo", synthetic_walk(300, seed=6))
    path = tmp_path / "demo" / v.version / "bars.npz"
    with np.load(path) as data:
        arrays = {k: data[k].copy() for k in data.files}
    arrays["close"][5] *= 1.01
    np.savez(path, **arrays)
    with pytest.raises(DatasetError, match="integrity"):
        store.load("demo", v.version)


def test_csv_parsing_requires_explicit_utc() -> None:
    good = "time,open,high,low,close,volume\n2024-01-01T00:00:00Z,1,2,0.5,1.5,10\n"
    assert parse_csv(good, instrument="eurusd", timeframe="H1", source="t").t[0] == START
    ms = f"time,open,high,low,close\n{START * 1000},1,2,0.5,1.5\n"
    assert parse_csv(ms, instrument="x", timeframe="H1", source="t", time_unit="ms").t[0] == START
    with pytest.raises(DatasetError, match="timezone"):
        parse_csv(
            "time,open,high,low,close\n2024-01-01T00:00:00,1,2,0.5,1.5\n",
            instrument="x",
            timeframe="H1",
            source="t",
        )


def test_bi5_decoder_keeps_bad_records_for_the_quality_gate() -> None:
    rec = [(0, 108000, 108100, 107900, 108200, 1.5), (60, 108100, 108000, 108300, 107800, 2.0)]
    raw = b"".join(struct.pack(">5if", *r) for r in rec)
    payload = lzma.compress(raw, format=lzma.FORMAT_ALONE)
    b = decode_bi5_bars(payload, instrument="EURUSD", day_start=START, point=100_000)
    assert len(b) == 2 and b.volume[0] == pytest.approx(1.5)
    assert "invalid_ohlc" in {i.code for i in data_quality.assess(b).issues}


def test_resample_and_alignment_have_no_lookahead() -> None:
    b = synthetic_walk(48, seed=7)
    h4 = resample(b, "H4")
    assert len(h4) == 12 and h4.high[0] == b.high[:4].max() and h4.close[0] == b.close[3]
    m = align_closed(h4, b)
    assert list(m[:8]) == [-1, -1, -1, 0, 0, 0, 0, 1]


# --- statistics -------------------------------------------------------------------


def test_statistics_against_known_values() -> None:
    assert stats.f_sf(4.0, 2, 30) == pytest.approx(0.0288, abs=2e-4)
    assert stats.t_sf_two_sided(2.042, 30) == pytest.approx(0.05, abs=1e-3)
    assert stats.benjamini_hochberg([0.01, 0.04, 0.03, 0.2]) == pytest.approx(
        [0.04, 0.0533, 0.0533, 0.2], abs=1e-3
    )
    rng = np.random.default_rng(0)
    pop = rng.normal(size=3000)
    sample = pop[:80] + 0.25
    signs = np.ones(80)
    analytic = stats.random_subset_p(sample, signs, pop)
    perm = stats.permutation_mean_test(sample, pop, n_perm=4000, seed=1)
    assert abs(analytic - perm) < 0.03
    assert stats.deflated_sharpe(0.1, 1000, 0, 3, 100, 0.001) < stats.deflated_sharpe(
        0.1, 1000, 0, 3, 2, 0.001
    )


# --- chart intelligence -------------------------------------------------------------


def test_swings_are_confirmed_only_after_k_bars() -> None:
    rows = [(10, 11, 9, 10)] * 5 + [(10, 20, 9, 10)] + [(10, 11, 9, 10)] * 5
    highs, _ = chart.swings(bars_from(rows), k=3)
    assert [(e.index, e.confirm) for e in highs] == [(5, 8)]


def test_fvg_and_structure_breaks() -> None:
    rows = [(10, 10.5, 9.5, 10)] * 20 + [
        (10, 10.4, 9.8, 10.2),
        (10.3, 12, 10.2, 11.9),
        (12, 12.5, 11, 12.4),
    ]
    ev = chart.fvgs(bars_from(rows), min_gap=0.1)
    assert ev and ev[-1].name == "fvg_bull" and ev[-1].confirm == 22
    # Up-swing, a swing low, then a close below it: a change of character.
    path = [10, 11, 12, 13, 14, 15, 14, 13, 12, 13, 14, 16, 17, 18, 17, 16, 15, 14, 13, 11, 10, 9]
    rows = [(p, p + 0.3, p - 0.3, p) for p in path]
    events, trend = chart.structure(bars_from(rows), k=2)
    names = [e.name for e in events]
    assert "bos_bull" in names and "choch_bear" in names
    assert trend[-1] == -1


def test_random_walk_yields_no_confident_chart_pattern() -> None:
    for seed in (1, 2):
        res = chart.analyze(synthetic_walk(3000, seed=seed), n_perm=0)
        assert all(p.confidence in ("none", "low") for p in res["patterns"]), seed
        assert all(p.definition and p.failure_conditions for p in res["patterns"])


# --- pattern discovery and causal research -----------------------------------------------


def test_discovery_finds_planted_sequence_and_not_noise() -> None:
    res = discovery.discover(planted(), n_perm=0)
    assert any(c["rule"].get("sequence") == "DDD" for c in res["accepted"])
    assert len(res["steps"]) == 10
    noise = discovery.discover(synthetic_walk(4000, seed=2), n_perm=0)
    assert noise["accepted"] == []
    for c in noise["rejected"]:
        assert c["reasons"] and "8_q_value" in c["steps"]


def test_causal_claims_are_graded_and_confounding_is_not_promoted() -> None:
    rng = np.random.default_rng(5)
    n = 2000
    x, z = rng.normal(size=n), rng.normal(size=n)
    y = np.r_[0, 0.6 * x[:-1]] + 0.5 * z + 0.5 * rng.normal(size=n)
    w = np.r_[0, 0.6 * z[:-1]] + 0.5 * rng.normal(size=n)
    v = np.r_[0, 0.6 * z[:-1]] + 0.5 * rng.normal(size=n)
    out = causal.analyze({"x": x, "y": y, "z": z, "w": w, "v": v})
    claims = {(r["cause"], r["effect"]): r["claim"] for r in out["relations"]}
    assert claims[("x", "y")] == "causal_candidate"
    assert claims[("z", "w")] == "causal_candidate"
    assert claims[("w", "v")] != "causal_candidate" and claims[("v", "w")] != "causal_candidate"
    assert (
        all(c in out["claim_levels"] for c in claims.values()) and "causal" not in claims.values()
    )
    assert out["assumptions"] and out["limitations"]
    cf = causal.counterfactual({"x": x, "y": y, "z": z}, "x", "y", 1, 1.0)
    assert (
        cf["coefficient"] == pytest.approx(0.6, abs=0.06)
        and cf["kind"] == "model_based_counterfactual"
    )


# --- strategies and backtesting ---------------------------------------------------------------


SPEC = {
    "long_when": [{"feature": "rsi14", "op": "<", "value": 30}],
    "short_when": [{"feature": "rsi14", "op": ">", "value": 70}],
    "exit": {"stop_atr": 1.5, "target_atr": 2.0, "max_bars": 10},
}


def test_spec_validation_limits() -> None:
    validate(SPEC)
    with pytest.raises(StrategyError):
        validate({"long_when": [{"feature": "nope", "op": "<", "value": 1}], "exit": SPEC["exit"]})
    with pytest.raises(StrategyError):
        validate({"long_when": [{"event": "fvg_bull"}] * 7, "exit": SPEC["exit"]})
    with pytest.raises(StrategyError):
        validate(
            {
                "long_when": [{"event": "fvg_bull"}],
                "exit": {"stop_atr": 0, "target_atr": 1, "max_bars": 5},
            }
        )
    assert fingerprint(SPEC) == fingerprint({**SPEC, "name": "renamed"})


def _always_long(stop: float = 1.0, target: float = 1.0, hold: int = 50) -> dict:
    return {
        "long_when": [{"feature": "close", "op": ">", "value": 0}],
        "exit": {"stop_atr": stop, "target_atr": target, "max_bars": hold},
    }


def test_fill_rules_next_open_spread_and_stop_first() -> None:
    rows = [(100, 101, 99, 100)] * 20
    rows += [(100, 100.5, 99.5, 100)]  # 20: entry bar for the signal at 19
    rows += [(100.2, 110, 90, 100)]  # 21: touches both stop and target
    b = bars_from(rows + [(100, 101, 99, 100)] * 3, spread=0.1)
    res = Simulator(b, _always_long(), start=19).run()
    first = res.trades[0]
    assert first.signal_index == 19 and first.entry_index == 20
    assert first.entry_price == pytest.approx(100.0 + 0.1)  # long buys at the ask
    assert (
        first.exit_index == 21 and first.exit_reason == "stop"
    )  # both touched: stop assumed first
    assert first.exit_price == pytest.approx(first.stop) and first.pnl < 0


def test_gap_through_stop_fills_at_open() -> None:
    rows = (
        [(100, 101, 99, 100)] * 21
        + [(100, 100.5, 99.8, 100.2), (90, 91, 89, 90)]
        + [(90, 91, 89, 90)] * 2
    )
    res = run_backtest(bars_from(rows), _always_long(hold=50), start=20)
    gap = next(t for t in res.trades if t.exit_index == 22)
    assert gap.exit_reason == "stop_gap" and gap.exit_price == pytest.approx(90.0)


def test_costs_delay_and_reproducibility() -> None:
    b = synthetic_walk(2000, seed=3)
    base = run_backtest(b, SPEC)
    again = run_backtest(b, SPEC)
    assert base.result_hash == again.result_hash
    costly = run_backtest(b, SPEC, costs=Costs(spread=0.05, slippage=0.02, commission_rate=0.0005))
    assert costly.metrics["total_return"] < base.metrics["total_return"]
    delayed = run_backtest(b, SPEC, costs=Costs(entry_delay=3))
    assert all(t.entry_index - t.signal_index == 3 for t in delayed.trades)
    with pytest.raises(ValueError):
        Costs(entry_delay=0)


def test_visual_payload_matches_backtest_records_and_replay() -> None:
    b = synthetic_walk(1500, seed=4)
    res = run_backtest(b, SPEC)
    payload = visual.chart_payload(b, res, higher_timeframe="H4")
    assert visual.verify_payload(payload, res, b) == []
    assert len(payload["trades"]) == len(res.trades) > 0
    assert payload["higher_timeframe"]["closed_index"][0] == -1
    tampered = {**payload, "trades": [dict(m) for m in payload["trades"]]}
    tampered["trades"][0]["entry_price"] += 1
    assert visual.verify_payload(tampered, res, b)
    first_entry = res.trades[0].entry_index
    frames = visual.replay(b, SPEC, [first_entry - 1, first_entry, len(b) - 1])
    assert frames[0]["open_trade"] is None and frames[0]["closed_trades"] == []
    assert (
        frames[1]["open_trade"]["trade_id"] == res.trades[0].trade_id or frames[1]["closed_trades"]
    )
    assert frames[-1]["equity"] == pytest.approx(res.equity[-1])
    html = visual.render_html(payload)
    assert "<svg" in html and "http" not in html.split("<script>")[1].replace(
        "http://www.w3.org/2000/svg", ""
    )


# --- generation, adversarial, portfolio -------------------------------------------------------


def test_generators_emit_valid_specs_and_respect_negative_knowledge() -> None:
    b = synthetic_walk(1500, seed=8)
    for name, fn in generation.GENERATORS.items():
        props = fn(b, seed=1)
        assert props, name
        for p in props:
            validate(p.spec)
    bo = generation.bayesian_optimize(
        b, generation.DEFAULT_TEMPLATE, generation.DEFAULT_SPACE, iterations=8
    )
    es = generation.evolution_strategy(
        b, generation.DEFAULT_TEMPLATE, generation.DEFAULT_SPACE, generations=2
    )
    assert bo and es
    banned = {p.fingerprint for p in generation.rule_based(b, n=10, seed=3)}
    again = generation.rule_based(b, n=10, seed=3, skip=lambda fp: fp in banned)
    assert not ({p.fingerprint for p in again} & banned)


def test_adversarial_report_is_reproducible_and_breaks_noise() -> None:
    b = synthetic_walk(2000, seed=9)
    r1 = adversarial.attack(b, SPEC, seed=4, monte_carlo_runs=200)
    r2 = adversarial.attack(b, SPEC, seed=4, monte_carlo_runs=200)
    assert r1["report_hash"] == r2["report_hash"]
    names = {t["test"] for t in r1["tests"]}
    for required in (
        "out_of_sample",
        "parameter_stability",
        "spread_x2",
        "slippage_0.05atr",
        "execution_delay_2",
        "liquidity_missed_fills_30pct",
        "volatility_shock_x3",
        "data_corruption_1pct",
        "walk_forward",
        "monte_carlo_drawdown",
        "consecutive_losses",
        "sensitivity",
        "regime_robustness",
        "deflated_sharpe",
        "overfitting_degradation",
    ):
        assert required in names
    assert r1["verdict"] == "broken"


def test_adversarial_lets_a_real_planted_edge_survive() -> None:
    spec = {
        "long_when": [{"sequence": "DDD"}],
        "exit": {"stop_atr": 1.5, "target_atr": 2.0, "max_bars": 10},
    }
    rep = adversarial.attack(
        planted(), spec, seed=0, trials=5, trial_sharpe_var=0.0005, monte_carlo_runs=300
    )
    assert rep["verdict"] == "survived", rep["failed"]


def test_portfolio_weights_and_dynamic_weights_use_past_only() -> None:
    rng = np.random.default_rng(1)
    r = {
        "a": rng.normal(0, 0.01, 800),
        "b": rng.normal(0, 0.02, 800),
        "c": rng.normal(0, 0.005, 800),
    }
    out = portfolio.analyze(r)
    for alloc in out["allocations"].values():
        w = np.array(list(alloc["weights"].values()))
        assert w.min() >= -1e-9 and w.sum() == pytest.approx(
            1.0, abs=1e-5
        )  # weights rounded to 6 dp
    rc = np.array(list(out["allocations"]["risk_parity"]["risk_contribution"].values()))
    assert rc.max() - rc.min() < 0.05
    mat = np.column_stack(list(r.values()))
    w1 = portfolio.dynamic_weights(mat, lookback=200, rebalance=50)
    changed = mat.copy()
    changed[400:] *= 5
    w2 = portfolio.dynamic_weights(changed, lookback=200, rebalance=50)
    assert np.allclose(w1[:401], w2[:401])


# --- store -------------------------------------------------------------------------------


@pytest.fixture
def store(tmp_path: Path) -> ResearchStore:
    return ResearchStore(f"sqlite:///{tmp_path / 'r.db'}")


def test_records_are_immutable(store: ResearchStore) -> None:
    from sqlalchemy.orm import Session

    from research.discovery.store import ExperimentRow

    exp = store.record_experiment(
        kind="t",
        subject="s",
        dataset="d@v",
        dataset_hash="h",
        series="synthetic",
        split={},
        params={},
        seed=1,
        metrics={"m": 1},
        verdict="ok",
        reasons=[],
        agent="a",
    )
    assert store.verify_experiment(exp["id"])
    with Session(store.engine) as s:
        row = s.get(ExperimentRow, exp["id"])
        row.verdict = "edited"
        with pytest.raises(StoreError, match="immutable"):
            s.commit()
    with Session(store.engine) as s:
        with pytest.raises(StoreError):
            s.delete(s.get(ExperimentRow, exp["id"]))
            s.commit()


def test_negative_knowledge_blocks_retest_until_new_data(store: ResearchStore) -> None:
    store.add_negative(
        fingerprint="abc",
        kind="strategy",
        hypothesis="rsi dip buy",
        method="rule_based",
        instrument="EURUSD",
        timeframe="H1",
        dataset="d@1",
        data_end=1000,
        failure_reason="test Sharpe <= 0",
        failed_tests=["test Sharpe <= 0"],
        metrics={},
        conditions={"costs": {}},
        agent="t",
        tags=["rsi"],
    )
    assert store.known_failure("abc", "EURUSD", "H1", 1000)
    assert store.known_failure("abc", "EURUSD", "H1", 2000) is None  # newer data: retest allowed
    assert store.known_failure("abc", "GBPUSD", "H1", 1000) is None
    assert store.search_negative("dip")[0]["fingerprint"] == "abc"
    assert store.search_negative("rsi", instrument="EURUSD", kind="strategy")


def test_dna_lineage_status_and_live_refusal(store: ResearchStore) -> None:
    parent = store.register_strategy(
        genome=SPEC,
        version_id=fingerprint(SPEC),
        method="manual",
        seed=0,
        complexity=5,
        parents=[],
        created_by="t",
    )
    child_spec = {**SPEC, "exit": {"stop_atr": 2.0, "target_atr": 2.0, "max_bars": 10}}
    child = store.register_strategy(
        genome=child_spec,
        version_id=fingerprint(child_spec),
        method="genetic",
        seed=1,
        complexity=5,
        parents=[parent["version_id"]],
        created_by="t",
    )
    assert child["strategy_id"] == parent["strategy_id"]
    assert len(store.lineage(parent["strategy_id"])) == 2
    vid = child["version_id"]
    with pytest.raises(LivePromotionRefused):
        store.promote(vid, "live", "operator")
    with pytest.raises(StoreError):
        store.promote(vid, "paper_candidate", "operator")  # not adversarially tested
    for status in ("backtested", "validated", "adversarial_survived"):
        store.transition(vid, status, "t")
    assert store.promote(vid, "paper_candidate", "operator") == "paper_candidate"
    with pytest.raises(LivePromotionRefused):
        store.transition(vid, "live", "operator")
    history = [h["status"] for h in store.strategy(vid)["history"]]
    assert history == [
        "draft",
        "backtested",
        "validated",
        "adversarial_survived",
        "paper_candidate",
    ]
    assert store.audit_log(action="strategy.promotion_refused")


# --- engine ------------------------------------------------------------------------------


FAST = ["rule_based", "ml_logistic", "multi_timeframe"]


def _engine(tmp_path: Path) -> tuple[DiscoveryEngine, DatasetStore, ResearchStore]:
    ds = DatasetStore(tmp_path / "ds")
    st = ResearchStore(f"sqlite:///{tmp_path / 'r.db'}")
    return DiscoveryEngine(ds, st, Limits(parallel=3)), ds, st


def test_agents_and_steps_are_complete() -> None:
    assert len(AGENTS) == 10 and sorted(s for a in AGENTS for s in a.steps) == list(range(1, 17))
    assert set(STEPS) == set(range(1, 17))


def test_cycle_on_random_walk_promotes_nothing(tmp_path: Path) -> None:
    eng, ds, st = _engine(tmp_path)
    v = ds.save("rw", synthetic_walk(3000, seed=11))
    cid = eng.start(CycleConfig("rw", v.version, generators=FAST))
    cyc = eng.wait(cid, 600)
    assert cyc["status"] == "completed", cyc["state"]["errors"]
    summary = cyc["state"]["results"]["16"]
    assert summary["adversarial_survivors"] == [] and summary["strategies_validated"] == 0
    assert summary["negative_records_added"] > 0 and summary["data_mode"] == "offline_historical"
    assert "synthetic" in summary["warning"]
    assert all(s["status"] != "paper_candidate" for s in st.list_strategies())
    # A second cycle on the same data does not retest the same failed rules.
    cid2 = eng.start(CycleConfig("rw", v.version, generators=FAST))
    cyc2 = eng.wait(cid2, 600)
    assert cyc2["status"] == "completed"
    first = {r["fingerprint"] for r in cyc["state"]["results"]["12"]["rows"]}
    second = {r["fingerprint"] for r in cyc2["state"]["results"]["12"]["rows"]}
    assert not (first & second)


def test_cycle_stops_on_rejected_data(tmp_path: Path) -> None:
    eng, ds, _ = _engine(tmp_path)
    bad = synthetic_walk(800, seed=12)
    bad.t[100] = bad.t[99]
    v = ds.save("bad", bad)
    cyc = eng.wait(eng.start(CycleConfig("bad", v.version, generators=FAST)), 120)
    assert cyc["status"] == "rejected_data"
    assert "duplicate_time" in cyc["state"]["results"]["2"]["critical"]
    assert "4" not in cyc["state"]["results"]


def test_cycle_failure_checkpoint_and_resume(tmp_path: Path) -> None:
    eng, ds, st = _engine(tmp_path)
    eng.limits.retries = 0
    v = ds.save("rw", synthetic_walk(2000, seed=13))
    cid = eng.start(CycleConfig("rw", v.version, generators=FAST, fail_at_step=11))
    cyc = eng.wait(cid, 600)
    assert cyc["status"] == "failed" and cyc["step"] == 10
    assert "injected failure" in cyc["state"]["errors"][0]["error"]
    eng.resume(cid)
    cyc = eng.wait(cid, 600)
    assert cyc["status"] == "completed" and cyc["step"] == 16
    starts = [a for a in st.audit_log(action="cycle.start") if a["subject"] == cid]
    assert sorted(a["detail"]["resume_from"] for a in starts) == [1, 11]


def test_cycle_cancellation(tmp_path: Path) -> None:
    eng, ds, _ = _engine(tmp_path)
    v = ds.save("rw", synthetic_walk(3000, seed=14))
    cid = eng.start(CycleConfig("rw", v.version))
    time.sleep(0.5)
    assert eng.cancel(cid)
    cyc = eng.wait(cid, 600)
    assert cyc["status"] == "cancelled" and cyc["step"] < 16


# --- API (end to end) ----------------------------------------------------------------------


def test_api_not_configured() -> None:
    client = TestClient(create_app(Settings(_env_file=None)))
    assert client.get("/api/v1/discovery/status").json()["status"] == "not_configured"
    r = client.get("/api/v1/discovery/datasets")
    assert r.status_code == 503 and r.json()["error"]["code"] == "research_not_configured"


def test_api_end_to_end(tmp_path: Path) -> None:
    client = TestClient(create_app(Settings(_env_file=None, research_data_path=str(tmp_path))))
    api = "/api/v1/discovery"
    st = client.get(f"{api}/status").json()
    assert st["status"] == "ok" and st["live_trading"] is False and st["agents"] == 10
    syn = client.post(
        f"{api}/datasets/synthetic", json={"dataset_id": "demo", "bars": 1500, "seed": 2}
    )
    assert syn.status_code == 201 and syn.json()["accepted"] is True
    ref = {"dataset_id": "demo", "version": syn.json()["version"]}
    chart_res = client.post(f"{api}/chart", json={**ref, "higher_timeframe": "H4"}).json()
    assert chart_res["patterns"] and all("definition" in p for p in chart_res["patterns"])
    bt = client.post(f"{api}/backtests", json={**ref, "spec": SPEC, "higher_timeframe": "H4"})
    assert bt.status_code == 200, bt.text
    body = bt.json()
    assert body["chart_matches_records"] is True
    assert len(body["chart"]["trades"]) == len(body["result"]["trades"])
    vid = body["strategy"]["version_id"]
    live = client.post(f"{api}/strategies/{vid}/promote", json={"target": "live"})
    assert live.status_code == 403 and live.json()["error"]["code"] == "live_trading_disabled"
    paper = client.post(f"{api}/strategies/{vid}/promote", json={"target": "paper_candidate"})
    assert paper.status_code == 400
    html = client.post(f"{api}/backtests/render", json={**ref, "spec": SPEC})
    assert html.status_code == 200 and "<svg" in html.text
    frames = client.post(
        f"{api}/replay", json={**ref, "spec": SPEC, "indices": [100, 1499]}
    ).json()["frames"]
    assert frames[-1]["index"] == 1499
    csv = "time,open,high,low,close\n" + "\n".join(
        f"{START + 3600 * i},1.1,{1.0 if i == 5 else 1.2},1.05,1.15" for i in range(300)
    )
    imp = client.post(
        f"{api}/datasets/csv",
        json={
            "dataset_id": "bad",
            "instrument": "EURUSD",
            "timeframe": "H1",
            "source": "test",
            "csv": csv,
        },
    )
    assert imp.status_code == 201 and imp.json()["accepted"] is False
    blocked = client.post(
        f"{api}/chart", json={"dataset_id": "bad", "version": imp.json()["version"]}
    )
    assert blocked.status_code == 422 and blocked.json()["error"]["code"] == "dataset_rejected"
    cyc = client.post(f"{api}/cycles", json={**ref, "generators": FAST})
    assert cyc.status_code == 202
    cid = cyc.json()["cycle_id"]
    deadline = time.time() + 300
    state = {}
    while time.time() < deadline:
        state = client.get(f"{api}/cycles/{cid}").json()
        if state["status"] in ("completed", "failed", "cancelled", "rejected_data"):
            break
        time.sleep(0.5)
    assert state["status"] == "completed", state.get("state", {}).get("errors")
    assert client.get(f"{api}/negative", params={"q": "Sharpe"}).json()["records"]
    assert client.get(f"{api}/experiments").json()["experiments"]
    assert client.get(f"{api}/audit").json()["audit"]
    assert len(client.get(f"{api}/agents").json()["agents"]) == 10
