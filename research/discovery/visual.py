"""Visual backtest payloads, replay and an offline HTML renderer.

Trade markers are derived from ``BacktestResult.trades`` and nothing else,
and ``verify_payload`` re-checks every marker against those records, so the
chart cannot show a trade the backtest did not make. Replay re-runs the same
``Simulator`` one candle at a time.
"""

from __future__ import annotations

import html
import json
from typing import Any

import numpy as np

from research.discovery import stats
from research.discovery.backtest import BacktestResult, Costs, Simulator
from research.discovery.bars import Bars, align_closed, resample


def chart_payload(
    bars: Bars,
    result: BacktestResult,
    *,
    start: int = 0,
    stop: int | None = None,
    higher_timeframe: str | None = None,
    max_candles: int = 5000,
) -> dict[str, Any]:
    stop = len(bars) if stop is None else min(stop, len(bars))
    if stop - start > max_candles:
        start = stop - max_candles
    candles = [
        {
            "i": i,
            "t": int(bars.t[i]),
            "o": float(bars.open[i]),
            "h": float(bars.high[i]),
            "l": float(bars.low[i]),
            "c": float(bars.close[i]),
            "v": float(bars.volume[i]),
        }
        for i in range(start, stop)
    ]
    markers = []
    for tr in result.trades:
        if tr.exit_index < start or tr.entry_index >= stop:
            continue
        markers.append(
            {
                "trade_id": tr.trade_id,
                "direction": "long" if tr.direction == 1 else "short",
                "signal_index": tr.signal_index,
                "entry_index": tr.entry_index,
                "entry_time": tr.entry_time,
                "entry_price": tr.entry_price,
                "exit_index": tr.exit_index,
                "exit_time": tr.exit_time,
                "exit_price": tr.exit_price,
                "exit_reason": tr.exit_reason,
                "stop": tr.stop,
                "target": tr.target,
                "size": tr.size,
                "pnl": tr.pnl,
                "r_multiple": tr.r_multiple,
            }
        )
    eq = result.equity
    offset = result.start_index
    equity = []
    for i in range(start, stop):
        j = i - offset
        if 0 <= j < len(eq) and np.isfinite(eq[j]):
            equity.append({"i": i, "t": int(bars.t[i]), "equity": float(eq[j])})
    peak = -np.inf
    drawdown = []
    for point in equity:
        peak = max(peak, point["equity"])
        drawdown.append(
            {"i": point["i"], "drawdown": (peak - point["equity"]) / peak if peak > 0 else 0.0}
        )
    payload: dict[str, Any] = {
        "instrument": bars.instrument,
        "timeframe": bars.timeframe,
        "series": bars.series,
        "dataset": result.dataset,
        "result_hash": result.result_hash,
        "strategy_fingerprint": result.strategy_fingerprint,
        "candles": candles,
        "trades": markers,
        "equity": equity,
        "drawdown": drawdown,
        "metrics": result.metrics,
        "window": {"start": start, "stop": stop},
    }
    if higher_timeframe:
        htf = resample(bars, higher_timeframe)
        mapping = align_closed(htf, bars)
        payload["higher_timeframe"] = {
            "timeframe": htf.timeframe,
            "candles": [
                {
                    "i": k,
                    "t": int(htf.t[k]),
                    "o": float(htf.open[k]),
                    "h": float(htf.high[k]),
                    "l": float(htf.low[k]),
                    "c": float(htf.close[k]),
                }
                for k in range(len(htf))
                if htf.t[k] + htf.step > bars.t[start] and htf.t[k] <= bars.t[stop - 1]
            ],
            # For each visible lower bar: the last higher bar that has closed.
            "closed_index": [int(mapping[i]) for i in range(start, stop)],
        }
    return payload


def verify_payload(payload: dict[str, Any], result: BacktestResult, bars: Bars) -> list[str]:
    """Every marker must match a trade record and the candles it sits on."""
    problems = []
    by_id = {t.trade_id: t for t in result.trades}
    window = payload["window"]
    expected = {
        t.trade_id
        for t in result.trades
        if not (t.exit_index < window["start"] or t.entry_index >= window["stop"])
    }
    shown = {m["trade_id"] for m in payload["trades"]}
    if shown != expected:
        problems.append(
            f"marker set differs from records: missing {sorted(expected - shown)[:5]}, "
            f"extra {sorted(shown - expected)[:5]}"
        )
    for m in payload["trades"]:
        tr = by_id.get(m["trade_id"])
        if tr is None:
            continue
        for key in (
            "entry_index",
            "exit_index",
            "entry_price",
            "exit_price",
            "stop",
            "target",
            "size",
            "pnl",
        ):
            if not np.isclose(m[key], getattr(tr, key)):
                problems.append(f"{tr.trade_id}: {key} differs")
        if m["entry_time"] != int(bars.t[tr.entry_index]) or m["exit_time"] != int(
            bars.t[tr.exit_index]
        ):
            problems.append(f"{tr.trade_id}: time does not match its candle")
        if tr.signal_index >= tr.entry_index:
            problems.append(f"{tr.trade_id}: filled on or before its signal bar")
        if tr.exit_reason == "target":
            hi = bars.high[tr.exit_index] + (
                0 if tr.direction == 1 else _spread(result, bars, tr.exit_index)
            )
            lo = bars.low[tr.exit_index] + (
                0 if tr.direction == 1 else _spread(result, bars, tr.exit_index)
            )
            if not (lo - 1e-9 <= tr.target <= hi + 1e-9):
                problems.append(f"{tr.trade_id}: target fill outside the exit candle")
    return problems


def _spread(result: BacktestResult, bars: Bars, i: int) -> float:
    fixed = result.costs.get("spread")
    if fixed is not None:
        return float(fixed)
    return float(bars.spread[i]) if bars.spread is not None else 0.0


def replay(
    bars: Bars,
    spec: dict[str, Any],
    indices: list[int],
    *,
    costs: Costs | None = None,
    risk_per_trade: float = 0.01,
    start: int = 0,
) -> list[dict[str, Any]]:
    """Simulator state after each requested candle, in candle order."""
    sim = Simulator(bars, spec, costs=costs, risk_per_trade=risk_per_trade, start=start)
    wanted = sorted({i for i in indices if start <= i < len(bars)})
    frames = []
    for target in wanted:
        while sim.i <= target and sim.step():
            pass
        frames.append(sim.snapshot())
    return frames


def compare(results: dict[str, BacktestResult]) -> dict[str, Any]:
    out = {}
    for name, res in results.items():
        eq = res.equity[np.isfinite(res.equity)]
        out[name] = {
            "metrics": res.metrics,
            "equity": [float(x) for x in eq[:: max(1, len(eq) // 1000)]],
            "max_drawdown": stats.max_drawdown(eq),
            "result_hash": res.result_hash,
        }
    return out


def render_html(payload: dict[str, Any], *, width: int = 1200, height: int = 520) -> str:
    """Self-contained HTML (inline SVG and a small replay script). No network."""
    data = json.dumps(payload, default=float)
    title = html.escape(
        f"{payload['instrument']} {payload['timeframe']} backtest ({payload['series']})"
    )
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>{title}</title>
<style>
body{{font-family:system-ui,sans-serif;margin:16px;background:#fafafa;color:#222}}
#m td{{padding:2px 10px}} .long{{fill:#1b7f3b}} .short{{fill:#b3261e}}
</style></head><body>
<h1 style="font-size:18px">{title}</h1>
<p>Markers come from the backtest trade records (result {html.escape(str(payload["result_hash"]))}).</p>
<label>Replay up to candle <input id="r" type="range" min="0" value="0"></label> <span id="rl"></span>
<svg id="c" width="{width}" height="{height}" role="img" aria-label="price chart"></svg>
<svg id="e" width="{width}" height="160" role="img" aria-label="equity curve"></svg>
<table id="m"></table>
<script>
const P = {data};
const C = P.candles, T = P.trades, E = P.equity;
const W = {width}, H = {height};
const r = document.getElementById('r'); r.max = C.length - 1; r.value = C.length - 1;
function draw(upto) {{
  const s = document.getElementById('c'); s.innerHTML = '';
  const vis = C.slice(0, upto + 1);
  const lo = Math.min(...vis.map(c => c.l)), hi = Math.max(...vis.map(c => c.h));
  const x = i => (i - C[0].i + 0.5) * W / C.length, y = p => H - 10 - (p - lo) / (hi - lo || 1) * (H - 20);
  const ns = 'http://www.w3.org/2000/svg';
  const el = (n, a) => {{ const e = document.createElementNS(ns, n); for (const k in a) e.setAttribute(k, a[k]); s.appendChild(e); return e; }};
  const bw = Math.max(1, W / C.length * 0.7);
  for (const c of vis) {{
    const col = c.c >= c.o ? '#1b7f3b' : '#b3261e';
    el('line', {{x1: x(c.i), x2: x(c.i), y1: y(c.h), y2: y(c.l), stroke: col}});
    el('rect', {{x: x(c.i) - bw / 2, y: y(Math.max(c.o, c.c)), width: bw, height: Math.max(1, Math.abs(y(c.o) - y(c.c))), fill: col}});
  }}
  const last = C[0].i + upto;
  for (const t of T) {{
    if (t.entry_index > last) continue;
    const open = t.exit_index > last, end = open ? last : t.exit_index;
    el('line', {{x1: x(t.entry_index), x2: x(end), y1: y(t.stop), y2: y(t.stop), stroke: '#b3261e', 'stroke-dasharray': '4 3'}});
    el('line', {{x1: x(t.entry_index), x2: x(end), y1: y(t.target), y2: y(t.target), stroke: '#1b7f3b', 'stroke-dasharray': '4 3'}});
    const m = el('circle', {{cx: x(t.entry_index), cy: y(t.entry_price), r: 4, class: t.direction}});
    m.appendChild(document.createElementNS(ns, 'title')).textContent = t.trade_id + ' ' + t.direction + ' size ' + t.size.toFixed(2);
    if (!open) {{
      const q = el('rect', {{x: x(t.exit_index) - 3, y: y(t.exit_price) - 3, width: 6, height: 6, fill: '#333'}});
      q.appendChild(document.createElementNS(ns, 'title')).textContent = t.trade_id + ' exit ' + t.exit_reason + ' R ' + t.r_multiple.toFixed(2);
    }}
  }}
  const es = document.getElementById('e'); es.innerHTML = '';
  const ev = E.filter(p => p.i <= last);
  if (ev.length > 1) {{
    const a = Math.min(...ev.map(p => p.equity)), b = Math.max(...ev.map(p => p.equity));
    const pts = ev.map(p => x(p.i) + ',' + (150 - (p.equity - a) / (b - a || 1) * 140)).join(' ');
    const pl = document.createElementNS(ns, 'polyline');
    pl.setAttribute('points', pts); pl.setAttribute('fill', 'none'); pl.setAttribute('stroke', '#1a5fb4');
    es.appendChild(pl);
  }}
  document.getElementById('rl').textContent = (C[upto] ? new Date(C[upto].t * 1000).toISOString() : '');
}}
r.oninput = () => draw(+r.value);
draw(C.length - 1);
document.getElementById('m').innerHTML = Object.entries(P.metrics).map(([k, v]) => '<tr><td>' + k + '</td><td>' + (typeof v === 'number' ? v.toFixed(4) : v) + '</td></tr>').join('');
</script></body></html>
"""
