"""Tests for the market-science knowledge system, point-in-time fundamentals,
the versioned knowledge base and the structured reasoning engine.

All data is fixture data with fake timestamps. No network, database server or
live market feed is used. The API tests run against SQLite files and the
in-process FastAPI app.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.config.settings import Settings
from app.main import create_app
from research.discovery import features
from research.discovery.bars import Bars
from research.knowledge import catalog as kc
from research.knowledge import documents, fundamentals, reasoning

T0 = 1_704_067_200  # 2024-01-01 00:00 UTC
LOCAL = ("127.0.0.1", 50000)
KEY = "k1:" + base64.b64encode(b"\x07" * 32).decode()
PW = "correct horse battery staple"


def _obs(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "name": "failed_breakout_bull",
        "instrument": "BTCUSDT",
        "timeframe": "H1",
        "time": 1000,
        "known_at": 1000,
        "series": "historical",
        "features": {"volume_z20": 2.5, "natr_change": 0.4, "ret1": -0.01},
        "context": {"regime": "ranging"},
        "data_available": ["ohlcv", "volume"],
        "timeframes": ["H1", "H4"],
        "invalidation": "close above the broken level",
    }
    base.update(over)
    return base


def _doc(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "doc_id": "test-doc",
        "title": "A test document",
        "domain": "quantitative_finance",
        "kind": "hypothesis",
        "text": "A test hypothesis about volatility and returns.",
        "source": {"name": "fixture", "url": "https://example.org/source"},
        "published_at": 100.0,
        "available_at": 200.0,
        "evidence_quality": "unverified",
    }
    base.update(over)
    return base


# --------------------------------------------------------------- 1. catalogue
def test_catalogue_covers_the_nine_domains_and_data_honesty() -> None:
    c = kc.catalog()
    ids = [d["id"] for d in c["domains"]]
    assert ids == [
        "market_structure",
        "price_action",
        "liquidity_order_flow",
        "technical_analysis",
        "quantitative_finance",
        "fundamental_macro",
        "behavioral_finance",
        "market_microstructure",
        "risk_portfolio",
    ]
    assert all(d["entry_count"] > 0 for d in c["domains"])
    assert len(c["entries"]) >= 100
    for e in c["entries"]:
        assert e["summary"] and e["limitations"], e["id"]
        assert e["epistemic_status"] in kc.EPISTEMIC_STATUSES
        assert set(e["data_required"]) <= set(kc.DATA_SOURCES)
        assert isinstance(e["inferable_from_ohlcv"], bool)
    # Order flow that needs the book or ticks is never marked inferable from OHLCV.
    for name in ("order_book_depth", "aggressive_buying_selling", "spread_analysis",
                 "order_flow_imbalance", "slippage"):
        e = kc.entry(f"liquidity_order_flow.{name}")
        assert e is not None and e["inferable_from_ohlcv"] is False, name
        assert set(e["data_required"]) & {"order_book", "ticks", "quotes", "execution"}
    assert kc.entry("fundamental_macro.inflation")["inferable_from_ohlcv"] is False
    assert "fundamentals" in kc.entry("fundamental_macro.inflation")["data_required"]
    assert kc.entry("fundamental_macro.economic_calendar")["inferable_from_ohlcv"] is False
    # Behavioural explanations are hypotheses, not facts.
    for e in kc.entries("behavioral_finance"):
        assert e["epistemic_status"] == "hypothesis", e["id"]
    # Every required technical topic is present.
    tech = {e["id"].split(".", 1)[1] for e in kc.entries("technical_analysis")}
    for name in ("moving_averages", "rsi", "macd", "atr", "bollinger_bands", "vwap",
                 "volume_indicators", "momentum_indicators", "trend_indicators",
                 "volatility_indicators", "chart_patterns", "indicator_combinations"):
        assert name in tech, name
    with pytest.raises(KeyError):
        kc.entries("not_a_domain")
    with pytest.raises(KeyError):
        kc.catalog(domain="not_a_domain")
    assert kc.catalog_hash() == kc.catalog_hash()
    assert len(kc.entries(status="hypothesis")) > 10


def test_correlated_indicators_share_one_evidence_group() -> None:
    groups = kc.indicator_groups()
    assert "rsi" in groups["momentum"] and "momentum_indicators" in groups["momentum"]
    assert "macd" in groups["trend"] and "moving_averages" in groups["trend"]
    assert "atr" in groups["volatility"] and "bollinger_bands" in groups["volatility"]
    collapsed = kc.independent_groups(["rsi", "momentum_indicators", "atr", "bollinger_bands",
                                       "macd", "moving_averages"])
    assert sorted(collapsed) == ["momentum", "trend", "volatility"]


# -------------------------------------------------------------- 2. indicators
def _bars(n: int = 120) -> Bars:
    rng = np.random.default_rng(7)
    close = 100.0 * np.exp(np.cumsum(rng.normal(0.0, 0.004, n)))
    open_ = np.concatenate(([100.0], close[:-1]))
    high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, 0.001, n)))
    low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, 0.001, n)))
    volume = rng.gamma(2.0, 500.0, n)
    return Bars(
        instrument="TEST", timeframe="H1", t=T0 + 3600 * np.arange(n),
        open=open_, high=high, low=low, close=close, volume=volume,
        source="fixture", series="synthetic",
    )


def test_new_indicators_are_causal_and_match_their_formulas() -> None:
    bars = _bars()
    close = bars.close
    line, sig, hist = features.macd(close)
    assert np.allclose(hist, line - sig)
    mid, upper, lower = features.bollinger(close, 20, 2.0)
    assert np.allclose(mid[19:], features.sma(close, 20)[19:])
    assert np.all(upper[19:] >= mid[19:]) and np.all(mid[19:] >= lower[19:])
    r = features.roc(close, 10)
    assert np.isnan(r[9]) and np.isfinite(r[10])
    assert r[10] == pytest.approx((close[10] / close[0] - 1.0) * 100.0)
    vw = features.vwap(bars)
    assert np.isfinite(vw[-1])
    # VWAP resets at the UTC day boundary (24 H1 bars).
    typical = (bars.high + bars.low + bars.close) / 3.0
    assert vw[24] == pytest.approx(typical[24])
    assert vw[24] != pytest.approx(vw[23])
    o = features.obv(bars)
    up = close[1] > close[0]
    expected = bars.volume[1] * (1 if up else -1 if close[1] < close[0] else 0)
    assert o[1] == pytest.approx(expected)
    # Causal: a feature value at i never changes when later bars are removed.
    for name in ("macd_hist", "bb_width", "bb_pctb", "vwap_dev", "obv_z20", "roc10"):
        full = features.compute(bars, [name])[name]
        cut = features.compute(bars.slice(0, 80), [name])[name]
        assert np.allclose(full[:80], cut, equal_nan=True), name


# ------------------------------------------------------ 3. document validation
def test_document_validation_refuses_untraceable_or_inconsistent_records() -> None:
    clean = documents.validate_document(_doc())
    assert clean["doc_id"] == "test-doc" and clean["kind"] == "hypothesis"
    with pytest.raises(documents.KnowledgeBaseError) as exc:
        documents.validate_document(_doc(source={"name": "no link"}))
    assert exc.value.code == "source_required"
    with pytest.raises(documents.KnowledgeBaseError) as exc:
        documents.validate_document(_doc(available_at=50.0))
    assert exc.value.code == "available_before_published"
    with pytest.raises(documents.KnowledgeBaseError) as exc:
        documents.validate_document(_doc(evidence_quality="high"))
    assert exc.value.code == "invalid_document"
    with pytest.raises(documents.KnowledgeBaseError):
        documents.validate_document(_doc(unknown_field=1))
    with pytest.raises(documents.KnowledgeBaseError) as exc:
        documents.validate_document(_doc(kind="fundamental_observation"))
    assert exc.value.code == "invalid_document"
    ok = documents.validate_document(
        _doc(kind="fundamental_observation", market="US", domain="fundamental_macro",
             source={"name": "BLS", "citation": "CPI release table 1"})
    )
    assert ok["market"] == "US" and ok["source"]["citation"] == "CPI release table 1"


def test_append_only_versions_hash_chain_and_tamper_detection(tmp_path: Path) -> None:
    path = tmp_path / "kb" / "knowledge.jsonl"
    now = [1000.0]
    kb = documents.KnowledgeBase(path, clock=lambda: now[0])
    v1 = kb.append(_doc())
    assert v1["version"] == 1 and v1["actor"] == "api"
    assert v1["record_hash"] == documents.record_hash(v1)
    now[0] = 1100.0
    v2 = kb.append(_doc(text="A corrected version of the test hypothesis.", available_at=300.0),
                   actor="researcher-1")
    assert v2["version"] == 2 and v2["actor"] == "researcher-1"
    assert v2["previous_hash"] == v1["record_hash"]
    hist = kb.history("test-doc")
    assert [h["version"] for h in hist] == [1, 2]
    assert hist[0]["record_hash"] == v1["record_hash"]  # the old version is unchanged
    assert kb.verify()["records"] == 2
    # Tampering with a stored line breaks the chain and is reported.
    text = path.read_text(encoding="utf-8").replace("A test document", "A tampered document", 1)
    path.write_text(text, encoding="utf-8")
    fresh = documents.KnowledgeBase(path)
    with pytest.raises(documents.KnowledgeBaseError) as exc:
        fresh.verify()
    assert exc.value.code == "corrupt_log"


# ------------------------------------- 4. point-in-time, supersede, outdated
def test_point_in_time_supersede_outdated_and_search(tmp_path: Path) -> None:
    kb = documents.KnowledgeBase(tmp_path / "kb.jsonl", clock=lambda: 1_000_000.0)
    base = _doc(doc_id="alpha-v1", text="liquidity sweep method note", published_at=50.0,
                available_at=100.0, supersedes=None)
    kb.append(base)
    kb.append(_doc(doc_id="alpha-v1", title="A test document v2",
                   text="liquidity sweep corrected note", published_at=250.0,
                   available_at=300.0))
    kb.append(_doc(doc_id="beta", title="Beta method", domain="technical_analysis",
                   kind="method", text="relative strength index notes", published_at=90.0,
                   available_at=100.0))
    kb.append(_doc(doc_id="gamma", title="Gamma review note", kind="limitation",
                   domain="risk_portfolio", text="drawdown review reminder", published_at=90.0,
                   available_at=100.0, review_after=500.0))
    kb.append(_doc(doc_id="delta", title="Delta newer", domain="market_structure",
                   text="future structure note", published_at=700.0, available_at=800.0))
    kb.append(_doc(doc_id="epsilon", title="Epsilon superseding beta",
                   domain="technical_analysis", kind="method", text="replacement for beta",
                   published_at=390.0, available_at=400.0, supersedes="beta"))

    assert kb.get("alpha-v1", as_of=50.0) is None
    at200 = kb.get("alpha-v1", as_of=200.0)
    assert at200 is not None and at200["version"] == 1 and at200["outdated"] is False
    at250 = kb.get("alpha-v1", as_of=250.0)
    assert at250["version"] == 1  # version 2 is not available yet
    at350 = kb.get("alpha-v1", as_of=350.0)
    assert at350["version"] == 2

    # Supersede: beta is current at 200, superseded by epsilon from 400.
    beta200 = kb.get("beta", as_of=200.0)
    assert beta200["superseded_by"] is None
    beta450 = kb.get("beta", as_of=450.0)
    assert beta450["superseded_by"] == "epsilon"
    assert beta450["outdated"] and "superseded_by:epsilon" in beta450["outdated_reasons"]
    q450 = kb.query(as_of=450.0)
    ids = [d["doc_id"] for d in q450["documents"]]
    assert "beta" in ids and "epsilon" in ids and "delta" not in ids
    current = kb.query(as_of=450.0, include_superseded=False)
    assert "beta" not in [d["doc_id"] for d in current["documents"]]

    # Outdated by review time.
    gamma450 = kb.get("gamma", as_of=450.0)
    assert gamma450["outdated"] is False
    gamma600 = kb.get("gamma", as_of=600.0)
    assert gamma600["outdated"] and "review_after_passed" in gamma600["outdated_reasons"]
    out = kb.outdated(as_of=600.0)
    assert "gamma" in [d["doc_id"] for d in out["documents"]]
    only_current = kb.query(as_of=600.0, include_outdated=False)
    assert "gamma" not in [d["doc_id"] for d in only_current["documents"]]

    # Point-in-time availability: delta only from 800.
    assert kb.get("delta", as_of=799.0) is None
    assert kb.get("delta", as_of=800.0)["version"] == 1

    # Search and filters.
    found = kb.query(text="liquidity sweep", as_of=350.0)
    assert found["documents"][0]["doc_id"] == "alpha-v1"
    assert found["documents"][0]["version"] == 2
    tech = kb.query(as_of=350.0, domain="technical_analysis")
    assert [d["doc_id"] for d in tech["documents"]] == ["beta"]
    methods = kb.query(as_of=350.0, kind="method")
    assert {d["doc_id"] for d in methods["documents"]} == {"beta"}
    assert kb.query(text="no-such-token", as_of=350.0)["total"] == 0

    # Supersede must exist and cannot predate its target.
    with pytest.raises(documents.KnowledgeBaseError) as exc:
        kb.append(_doc(doc_id="zeta", supersedes="missing", published_at=10.0, available_at=20.0))
    assert exc.value.code == "unknown_superseded_document"
    with pytest.raises(documents.KnowledgeBaseError) as exc:
        kb.append(_doc(doc_id="eta", supersedes="beta", published_at=10.0, available_at=20.0))
    assert exc.value.code == "invalid_document"


# ------------------------------------------------------- 5. contradictions
def test_contradictions_explicit_claim_scope_and_supersede(tmp_path: Path) -> None:
    kb = documents.KnowledgeBase(tmp_path / "kb.jsonl", clock=lambda: 1_000_000.0)

    def claim_doc(doc_id: str, stance: str, market: str = "BTCUSDT", value: Any = None,
                  available: float = 100.0, **extra: Any) -> dict[str, Any]:
        claim: dict[str, Any] = {
            "subject": "BTCUSDT volatility", "predicate": "predicts returns", "stance": stance,
        }
        if value is not None:
            claim["value"] = value
        return _doc(doc_id=doc_id, title=f"Claim {doc_id}", market=market, claim=claim,
                    available_at=available, published_at=available - 10, **extra)

    kb.append(claim_doc("claim-support", "supports"))
    assert kb.contradictions(as_of=150.0)["count"] == 0
    kb.append(claim_doc("claim-refute", "refutes", available=200.0))
    found = kb.contradictions(as_of=250.0)
    assert found["count"] == 1
    pair = found["contradictions"][0]
    assert {pair["a"], pair["b"]} == {"claim-support", "claim-refute"}
    assert pair["kind"] == "claim" and "opposite stance" in pair["reason"]
    # Different market scope is not a contradiction.
    kb.append(claim_doc("claim-eu", "refutes", market="EU", available=200.0))
    assert kb.contradictions(as_of=250.0, doc_id="claim-eu")["count"] == 0
    # Same stance, different numeric values is a contradiction.
    kb.append(claim_doc("claim-value-a", "supports", value=3.0, available=100.0))
    kb.append(claim_doc("claim-value-b", "supports", value=3.4, available=100.0))
    values = kb.contradictions(as_of=250.0, doc_id="claim-value-a")["contradictions"]
    assert any("different values" in p["reason"] for p in values)
    # Superseding the refuting document removes the conflict from the present.
    kb.append(claim_doc("claim-refute-v2", "neutral", available=300.0,
                        supersedes="claim-refute"))
    after = kb.contradictions(as_of=350.0)
    ids = {p["a"] for p in after["contradictions"]} | {p["b"] for p in after["contradictions"]}
    assert "claim-refute" not in ids
    # Explicit contradiction declared as a relationship.
    kb.append(_doc(
        doc_id="explicit-a", title="Explicit A", available_at=100.0, published_at=90.0,
        relationships=[{"type": "contradicts", "target": "explicit-b"}],
    ))
    kb.append(_doc(doc_id="explicit-b", title="Explicit B", available_at=100.0,
                   published_at=90.0))
    explicit = kb.contradictions(as_of=200.0, doc_id="explicit-a")["contradictions"]
    assert any(p["kind"] == "explicit" for p in explicit)


# -------------------------------------------------------- 6. fundamentals gate
def test_fundamentals_point_in_time_gate() -> None:
    obs = {
        "indicator": "us_cpi_yoy", "market": "US", "value": 3.1, "unit": "%",
        "period": "2026-11", "published_at": 1000.0, "available_at": 1300.0,
        "source": {"name": "US Bureau of Labor Statistics", "url": "https://www.bls.gov/cpi/"},
    }
    clean = fundamentals.validate_observation(obs)
    assert clean["value"] == 3.1 and clean["value_type"] == "actual"
    assert fundamentals.is_available(clean, 1200.0) is False
    assert fundamentals.is_available(clean, 1300.0) is True
    revised = {
        **obs, "value": 3.2, "value_type": "revised", "revision_of": "us_cpi_yoy@2026-11",
        "published_at": 1800.0, "available_at": 1800.0,
        "source": {"name": "US Bureau of Labor Statistics", "citation": "CPI revision table"},
    }
    result = fundamentals.point_in_time([obs, revised], 1500.0)
    assert result["counts"] == {"available": 1, "excluded_not_yet_available": 1, "invalid": 0}
    assert result["available"][0]["value"] == 3.1
    assert result["excluded_not_yet_available"][0]["indicator"] == "us_cpi_yoy"
    # At 1200 the value is published but not yet available: excluded.
    early = fundamentals.point_in_time([obs], 1200.0)
    assert early["available"] == [] and early["counts"]["excluded_not_yet_available"] == 1
    # Invalid records are reported and never used.
    bad = [
        {**obs, "market": ""},
        {**obs, "source": {"name": "no link"}},
        {**obs, "available_at": 900.0},
        {"indicator": "x"},
    ]
    checked = fundamentals.point_in_time(bad, 9999.0)
    assert checked["available"] == [] and len(checked["invalid"]) == 4
    codes = {item["code"] for item in checked["invalid"]}
    assert "available_before_published" in codes and "source_required" in codes
    with pytest.raises(fundamentals.FundamentalError):
        fundamentals.validate_observation({**obs, "source": {"name": "x", "url": "ftp://x"}})
    with pytest.raises(fundamentals.FundamentalError):
        fundamentals.validate_observation({**obs, "value": float("nan")})
    with pytest.raises(fundamentals.FundamentalError):
        fundamentals.point_in_time([obs], float("inf"))


# ----------------------------------------------------------- 7. reasoning
def test_reasoning_has_all_sections_derived_questions_and_no_trade() -> None:
    record = reasoning.analyze({"observation": _obs()}, created_at=123.0)
    assert list(record)[1:12] == list(reasoning.REQUIRED_SECTIONS)
    assert record["schema"] == reasoning.SCHEMA
    assert record["question"]["text"] == "Why did the breakout fail?"
    assert "failed_breakout_bull" in record["question"]["generated_from"]
    assert record["observation"]["series"] == "historical"
    assert "historical" in record["observation"]["label"]
    assert record["hypotheses"] and all(h["status"] == "untested" for h in record["hypotheses"])
    assert any(h["catalog_ref"] == "liquidity_order_flow.liquidity_sweeps"
               for h in record["hypotheses"])
    assert record["evidence"] == [] and record["counter_evidence"] == []
    assert record["counter_evidence_note"]
    limits = " ".join(record["causal_limitations"]).lower()
    assert "not observable from ohlcv" in limits
    assert "association, not causation" in limits
    assert record["probability"]["status"] == "not_calibrated"
    assert record["probability"]["posterior"] is None
    assert record["invalidation"] == ["close above the broken level"]
    decision = record["decision"]
    assert decision["value"] == "insufficient_evidence"
    assert decision["trading_instruction"] is False and decision["live_execution"] == "refused"
    assert "buy" not in decision["text"].lower() and "sell" not in decision["text"].lower()
    assert record["not_trading_advice"] is True and record["live_execution"] == "refused"
    assert record["monitoring"] and any("next H1 bar" in m["when"] for m in record["monitoring"])
    questions = {q["question"]: q["trigger"] for q in record["autonomous_questions"]}
    for expected in ("Why did price move?", "Why did volume increase?",
                     "Why did volatility expand?", "Why did the breakout fail?",
                     "Is this a genuine trend or temporary movement?",
                     "What changed compared with previous observations?",
                     "What evidence contradicts the current interpretation?",
                     "What would invalidate this hypothesis?",
                     "Which timeframe provides stronger evidence?",
                     "Is liquidity sufficient?",
                     "What additional data would reduce uncertainty?"):
        assert expected in questions, expected
        assert questions[expected]
    assert "order_book" in questions["What additional data would reduce uncertainty?"]
    # Questions come from the observation: a quiet observation does not get the
    # volume, volatility, breakout or timeframe questions.
    quiet = reasoning.questions_for(_obs(name="price_move", features={}, context={},
                                        timeframes=None, data_available=["ohlcv", "volume",
                                                                         "order_book", "ticks",
                                                                         "fundamentals",
                                                                         "macro_calendar"]))
    quiet_texts = [q["question"] for q in quiet]
    assert "Why did price move?" in quiet_texts
    assert "Why did volume increase?" not in quiet_texts
    assert "Why did volatility expand?" not in quiet_texts
    assert "Why did the breakout fail?" not in quiet_texts
    # Deterministic hash for identical inputs and creation time.
    again = reasoning.analyze({"observation": _obs()}, created_at=123.0)
    assert again == record
    later = reasoning.analyze({"observation": _obs()}, created_at=456.0)
    assert later["deterministic_hash"] == record["deterministic_hash"]
    assert later["reasoning_hash"] != record["reasoning_hash"]


def test_reasoning_volume_and_backtest_questions() -> None:
    volume = reasoning.analyze({
        "observation": _obs(name="volume_spike", features={"volume_z20": 2.0}, context={},
                            timeframes=None, data_available=["ohlcv", "volume"])
    }
    , created_at=1.0)
    assert volume["question"]["text"] == "Why did volume increase?"
    assert "Why did volume increase?" in [q["question"] for q in volume["autonomous_questions"]]
    backtest = reasoning.analyze({
        "observation": _obs(name="backtest_review", kind="backtest", features={"sharpe": 1.5},
                            context={}, timeframes=None, data_available=["ohlcv"])
    }, created_at=1.0)
    qs = [q["question"] for q in backtest["autonomous_questions"]]
    assert "Could the result be caused by data leakage or overfitting?" in qs
    # The standalone helper derives the same observation-based questions.
    standalone = reasoning.questions_for(_obs())
    record = reasoning.analyze({"observation": _obs()}, created_at=123.0)
    assert standalone == record["autonomous_questions"]


def test_reasoning_supported_decision_needs_validation_evidence_and_real_data() -> None:
    evidence = {
        "id": "ev_1", "claim": "Walk-forward windows kept the sign.", "source": "validation run 42",
        "known_at": 900.0, "stance": "supports", "quality": "moderate",
        "quality_basis": "pre-registered walk-forward, 6 windows, unfiltered",
        "hypothesis_id": "h1",
    }
    hypothesis = {
        "id": "h1", "statement": "Price moved because of a momentum impulse.",
        "status": "supported", "validation_ref": "verification_report:vr_42",
    }
    payload = {
        "observation": _obs(name="price_move", features={}, context={}, timeframes=None,
                            data_available=["ohlcv"],
                            data_missing=["order_book", "ticks", "fundamentals",
                                          "macro_calendar"]),
        "hypotheses": [hypothesis],
        "evidence": [evidence],
    }
    record = reasoning.analyze(payload, created_at=1.0)
    assert record["decision"]["value"] == "hypothesis_supported"
    assert record["hypotheses"][0]["evidence_for"] == ["ev_1"]
    assert "not a profitability claim" in record["decision"]["text"]
    # A supported status without linked supporting evidence is downgraded.
    unlinked = json.loads(json.dumps(payload))
    unlinked["evidence"][0].pop("hypothesis_id")
    assert reasoning.analyze(unlinked)["decision"]["value"] == "hypothesis_open"
    # A supported or rejected hypothesis must name its validation record.
    bad = json.loads(json.dumps(payload))
    bad["hypotheses"][0].pop("validation_ref")
    with pytest.raises(reasoning.ReasoningError) as exc:
        reasoning.analyze(bad)
    assert exc.value.code == "validation_ref_required"
    # Evidence known after the analysis cut is excluded, not used.
    future = json.loads(json.dumps(payload))
    future["evidence"][0]["known_at"] = 2000.0
    excluded = reasoning.analyze(future, created_at=1.0)
    assert len(excluded["excluded_lookahead_evidence"]) == 1
    assert excluded["decision"]["value"] == "hypothesis_open"
    assert any("look-ahead" in c for c in excluded["causal_limitations"])
    # Synthetic data can never carry a supported decision.
    synthetic = json.loads(json.dumps(payload))
    synthetic["observation"]["series"] = "synthetic"
    syn = reasoning.analyze(synthetic, created_at=1.0)
    assert syn["decision"]["value"] == "hypothesis_open"
    assert any("Synthetic" in c for c in syn["causal_limitations"])
    # Counter-evidence is shown separately and never hidden.
    counter = json.loads(json.dumps(payload))
    counter["evidence"].append({
        "id": "ev_2", "claim": "Out-of-sample sign reversed.", "source": "holdout run",
        "known_at": 950.0, "stance": "refutes", "hypothesis_id": "h1",
    })
    with_counter = reasoning.analyze(counter)
    assert [e["id"] for e in with_counter["counter_evidence"]] == ["ev_2"]
    assert with_counter["hypotheses"][0]["evidence_against"] == ["ev_2"]
    # All rejected hypotheses -> rejected decision.
    rejected = json.loads(json.dumps(payload))
    rejected["hypotheses"][0].update({"status": "rejected", "validation_ref": "vr_43"})
    rejected["evidence"][0]["stance"] = "refutes"
    assert reasoning.analyze(rejected)["decision"]["value"] == "hypothesis_rejected"
    # No hypotheses -> observe only.
    observe = reasoning.analyze({"observation": payload["observation"], "hypotheses": []})
    assert observe["decision"]["value"] == "observe_only"
    assert observe["hypotheses"] == []


def test_reasoning_probability_requires_recorded_sources_and_respects_cut() -> None:
    obs = _obs(name="price_move", features={}, context={}, timeframes=None,
               data_available=["ohlcv"])
    raw = {"prior": 0.5, "likelihood_ratios": [
        {"value": 2.0, "source": "study A, table 2", "known_at": 900.0}
    ]}
    record = reasoning.analyze({"observation": obs, "probability": raw}, as_of=1500.0,
                               created_at=1.0)
    assert record["probability"]["status"] == "calibrated"
    assert record["probability"]["posterior"] == pytest.approx(2.0 / 3.0, abs=1e-5)
    with pytest.raises(reasoning.ReasoningError) as exc:
        reasoning.analyze({"observation": obs, "probability": {
            "prior": 0.5, "likelihood_ratios": [{"value": 2.0, "known_at": 900.0}]
        }})
    assert exc.value.code == "invalid_probability"
    with pytest.raises(reasoning.ReasoningError) as exc:
        reasoning.analyze({"observation": obs, "probability": {
            "prior": 0.5, "likelihood_ratios": [
                {"value": 2.0, "source": "study A", "known_at": 1600.0}
            ]
        }}, as_of=1500.0)
    assert exc.value.code == "future_calibration_evidence"
    for prior in (0.0, 1.0, 0.5):
        raw2 = {"prior": prior, "likelihood_ratios": [
            {"value": 2.0, "source": "study A", "known_at": 900.0}
        ]}
        if prior == 0.5:
            with pytest.raises(reasoning.ReasoningError):
                reasoning.analyze({"observation": obs, "probability": {**raw2, "extra": 1}})
        else:
            with pytest.raises(reasoning.ReasoningError):
                reasoning.analyze({"observation": obs, "probability": raw2}, as_of=1500.0)
    with pytest.raises(reasoning.ReasoningError) as exc:
        reasoning.analyze({"observation": _obs(known_at=500, time=1000)})
    assert exc.value.code == "invalid_observation"


# ------------------------------------------------------- 7b. backtest metrics
def test_required_backtest_metrics_added_without_changing_existing() -> None:
    from research.discovery.backtest import Costs, metrics, run_backtest

    bars = _bars(400)
    rule = {
        "long_when": [{"feature": "rsi14", "op": "<", "value": 45}],
        "short_when": [{"feature": "rsi14", "op": ">", "value": 55}],
        "exit": {"stop_atr": 1.0, "target_atr": 1.5, "max_bars": 10},
    }
    res = run_backtest(
        bars, rule, costs=Costs(spread=0.05, slippage=0.02, commission_rate=0.0005)
    )
    m = res.metrics
    assert m["trades"] > 0, "fixture should produce trades"
    required = (
        "gross_pnl", "net_pnl", "total_return", "annualized_return", "win_rate", "avg_win",
        "avg_loss", "profit_factor", "expectancy_r", "max_drawdown", "sharpe", "sortino",
        "calmar", "exposure", "avg_bars_held", "trades", "total_commission", "spread_cost",
        "slippage_cost", "max_consecutive_wins", "max_consecutive_losses",
    )
    for key in required:
        assert key in m, key
    assert m["slippage_cost"] > 0
    assert m["gross_pnl"] == pytest.approx(
        m["net_pnl"] + m["total_commission"] + m["spread_cost"] + m["slippage_cost"]
    )
    streak = best = 0
    for trade in res.trades:
        streak = streak + 1 if trade.pnl > 0 else 0
        best = max(best, streak)
        assert trade.slippage_cost > 0
    assert m["max_consecutive_wins"] == best
    assert m["max_drawdown"] > 0
    assert m["calmar"] == pytest.approx(m["annualized_return"] / m["max_drawdown"])
    # The default annualisation is kept; an explicit periods_per_year changes only
    # the annualised metrics.
    default = metrics(res.trades, res.equity, res.initial_equity, bars.step)
    other = metrics(res.trades, res.equity, res.initial_equity, bars.step, periods_per_year=365)
    for key in ("total_return", "max_drawdown", "win_rate", "profit_factor", "trades",
                "avg_trade", "gross_pnl", "net_pnl", "slippage_cost"):
        assert default[key] == other[key]
    assert default["annualized_return"] != other["annualized_return"]
    assert default == metrics(res.trades, res.equity, res.initial_equity, bars.step)


# --------------------------------------------------------------- 8. HTTP API
def _app(tmp_path: Path, **kw: Any) -> Any:
    base: dict[str, Any] = {
        "research_data_path": str(tmp_path / "research"),
        "workflow_url": f"sqlite:///{tmp_path / 'wf.db'}",
        "knowledge_path": str(tmp_path / "kb" / "knowledge.jsonl"),
    }
    base.update(kw)
    return create_app(Settings(**base))


def _code(res: Any) -> str:
    try:
        return res.json()["error"]["code"]
    except Exception:
        return ""


def test_knowledge_and_reasoning_api(tmp_path: Path) -> None:
    app = _app(tmp_path)
    client = TestClient(app, client=LOCAL)
    res = client.get("/api/v1/knowledge/catalog")
    assert res.status_code == 200, res.text
    body = res.json()
    assert len(body["domains"]) == 9 and len(body["entries"]) >= 100
    assert body["catalog_hash"] and body["version"] == kc.CATALOG_VERSION
    res = client.get("/api/v1/knowledge/catalog/liquidity_order_flow.order_book_depth")
    assert res.status_code == 200 and res.json()["entry"]["inferable_from_ohlcv"] is False
    assert client.get("/api/v1/knowledge/catalog/nope").status_code == 404
    assert _code(client.get("/api/v1/knowledge/catalog?domain=bad")) == "invalid_request"

    # Documents need THANOS_KNOWLEDGE_PATH; this app has it.
    empty = client.get("/api/v1/knowledge/documents")
    assert empty.status_code == 200 and empty.json()["total"] == 0
    first = client.post("/api/v1/knowledge/documents", json=_doc(
        doc_id="api-doc", title="Volatility note", domain="quantitative_finance",
        kind="method", text="volatility clustering note", published_at=100.0,
        available_at=200.0, claim={"subject": "volatility", "predicate": "clusters",
                                   "stance": "supports"},
    ))
    assert first.status_code == 200, first.text
    assert first.json()["stored"] is True
    assert first.json()["document"]["version"] == 1
    second = client.post("/api/v1/knowledge/documents", json=_doc(
        doc_id="api-doc", title="Volatility note v2", domain="quantitative_finance",
        kind="method", text="volatility clustering note corrected", published_at=250.0,
        available_at=300.0,
    ))
    assert second.status_code == 200 and second.json()["document"]["version"] == 2
    conflict = client.post("/api/v1/knowledge/documents", json=_doc(
        doc_id="api-doc-refute", title="Volatility refute", domain="quantitative_finance",
        kind="hypothesis", text="volatility does not cluster", published_at=100.0,
        available_at=200.0, claim={"subject": "volatility", "predicate": "clusters",
                                   "stance": "refutes"},
        relationships=[{"type": "contradicts", "target": "api-doc"}],
    ))
    assert conflict.status_code == 200, conflict.text
    assert any(c["kind"] == "claim" for c in conflict.json()["contradictions"])
    assert any(c["kind"] == "explicit" for c in conflict.json()["contradictions"])

    before = client.get("/api/v1/knowledge/documents?as_of=150")
    assert before.status_code == 200 and before.json()["total"] == 0
    assert client.get("/api/v1/knowledge/documents/api-doc?as_of=150").status_code == 404
    at250 = client.get("/api/v1/knowledge/documents?as_of=250")
    assert at250.status_code == 200 and at250.json()["total"] == 2
    listed = {d["doc_id"]: d["version"] for d in at250.json()["documents"]}
    assert listed == {"api-doc": 1, "api-doc-refute": 1}
    search = client.get("/api/v1/knowledge/documents", params={"q": "volatility", "as_of": 350})
    assert search.status_code == 200
    assert {d["doc_id"] for d in search.json()["documents"]} == {"api-doc", "api-doc-refute"}
    got = client.get("/api/v1/knowledge/documents/api-doc?as_of=350")
    assert got.json()["document"]["version"] == 2 and got.json()["versions"] == 2
    hist = client.get("/api/v1/knowledge/documents/api-doc/history")
    assert hist.status_code == 200 and hist.json()["count"] == 2
    contra = client.get("/api/v1/knowledge/contradictions", params={"as_of": 250})
    assert contra.status_code == 200 and contra.json()["count"] == 2
    contra350 = client.get("/api/v1/knowledge/contradictions", params={"as_of": 350})
    assert contra350.status_code == 200
    assert {p["kind"] for p in contra350.json()["contradictions"]} == {"explicit"}
    outdated = client.get("/api/v1/knowledge/outdated?as_of=100000")
    assert outdated.status_code == 200
    assert hist.json()["versions"][0]["record_hash"]
    bad = client.post("/api/v1/knowledge/documents", json=_doc(available_at=10.0))
    assert bad.status_code == 400 and _code(bad) == "available_before_published"

    # Fundamentals point-in-time gate over HTTP.
    macro = {
        "indicator": "us_cpi_yoy", "market": "US", "value": 3.1, "unit": "%",
        "period": "2026-11", "published_at": 1000.0, "available_at": 1300.0,
        "source": {"name": "BLS", "url": "https://www.bls.gov/cpi/"},
    }
    gate = client.post("/api/v1/knowledge/fundamentals/available",
                       json={"observations": [macro], "decision_time": 1200.0})
    assert gate.status_code == 200
    assert gate.json()["available"] == [] and gate.json()["counts"][
        "excluded_not_yet_available"
    ] == 1
    gate2 = client.post("/api/v1/knowledge/fundamentals/available",
                        json={"observations": [macro], "decision_time": 1300.0})
    assert gate2.status_code == 200 and gate2.json()["counts"]["available"] == 1
    assert client.post("/api/v1/knowledge/fundamentals/available",
                       json={"observations": [macro]}).status_code == 400

    # Reasoning over HTTP.
    analyzed = client.post("/api/v1/reasoning/analyze", json={"observation": _obs()})
    assert analyzed.status_code == 200, analyzed.text
    rec = analyzed.json()
    for section in reasoning.REQUIRED_SECTIONS:
        assert section in rec
    assert rec["decision"]["trading_instruction"] is False
    invalid = client.post("/api/v1/reasoning/analyze", json={"observation": {"name": "x"}})
    assert invalid.status_code == 400 and _code(invalid) == "invalid_observation"


def test_knowledge_api_is_503_without_storage_and_enforces_auth(tmp_path: Path) -> None:
    app = _app(tmp_path / "nostore", knowledge_path=None)
    client = TestClient(app, client=LOCAL)
    res = client.get("/api/v1/knowledge/documents")
    assert res.status_code == 503 and _code(res) == "knowledge_not_configured"
    assert client.get("/api/v1/knowledge/catalog").status_code == 200

    enforced = create_app(Settings(
        auth_mode="enforced",
        security_url=f"sqlite:///{tmp_path / 'sec.db'}",
        secret_keys=KEY,
        research_data_path=str(tmp_path / "research2"),
        workflow_url=f"sqlite:///{tmp_path / 'wf2.db'}",
        knowledge_path=str(tmp_path / "kb2" / "knowledge.jsonl"),
    ))
    anon = TestClient(enforced, client=LOCAL)
    assert anon.get("/api/v1/knowledge/catalog").status_code == 401
    assert anon.post("/api/v1/reasoning/analyze", json={"observation": _obs()}).status_code == 401
    identity = enforced.state.security.identity
    identity.bootstrap_owner("root", PW)
    token = identity.login("root", PW)["token"]
    headers = {"Authorization": f"Bearer {token}"}
    ok = anon.get("/api/v1/knowledge/catalog", headers=headers)
    assert ok.status_code == 200, ok.text
    stored = anon.post("/api/v1/knowledge/documents", json=_doc(), headers=headers)
    assert stored.status_code == 200, stored.text
    assert stored.json()["document"]["actor"] not in ("", "api")
