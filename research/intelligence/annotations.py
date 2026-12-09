"""Chart annotations that say when each mark could have been known.

Kinds:

- ``known_at_time``: the event was knowable at the close of its own bar.
- ``confirmed_later``: the mark sits on an earlier bar (a swing high, say)
  but was only knowable at ``visible_from``; a replay shows it from then.
- ``retrospective``: computed with the whole sample (outcome labels, pattern
  evaluations). Never shown in a replay; only after the data end.
- ``hypothetical_signal``: where a research pattern fired. Not a trade.
- ``executed_trade``: only from a backtest or paper record given explicitly,
  with its source; research never creates one.

``consistency_check`` re-detects on truncated data to prove that what a
replay shows at time t was computable with data up to t. Chart and report
carry the same ``events_hash``.
"""

from __future__ import annotations

import hashlib
import html
import json
from collections.abc import Callable, Iterable
from typing import Any

import numpy as np

from research.discovery.bars import Bars, dataset_label
from research.discovery.features import atr
from research.intelligence.events import EventRecord, as_of, events_hash

KINDS = (
    "known_at_time",
    "confirmed_later",
    "retrospective",
    "hypothetical_signal",
    "executed_trade",
)
TRADE_SOURCES = ("backtest", "paper")
STYLE = {
    "known_at_time": {"marker": "circle", "colour": "#1f77b4"},
    "confirmed_later": {"marker": "diamond", "colour": "#9467bd"},
    "retrospective": {"marker": "square-outline", "colour": "#7f7f7f"},
    "hypothetical_signal": {"marker": "triangle-outline", "colour": "#ff7f0e"},
    "executed_trade": {"marker": "triangle-filled", "colour": "#2ca02c"},
}


class AnnotationError(ValueError):
    pass


def _aid(*parts: Any) -> str:
    return "ann_" + hashlib.sha256(json.dumps(parts, default=str).encode()).hexdigest()[:16]


def from_events(events: Iterable[EventRecord]) -> list[dict[str, Any]]:
    out = []
    seen: set[str] = set()
    for e in events:
        if e.event_id in seen:
            continue  # the same event reached through two routes is drawn once
        seen.add(e.event_id)
        kind = "known_at_time" if e.confirm == e.index else "confirmed_later"
        out.append(
            {
                "annotation_id": _aid("evt", e.event_id),
                "kind": kind,
                "ref": e.event_id,
                "label": e.name,
                "family": e.family,
                "time": e.time,
                "index": e.index,
                "visible_from": e.known_at,
                "price": e.price,
                "direction": e.direction,
                "status": e.status,
                "algorithm": f"{e.algorithm}@{e.algorithm_version}",
            }
        )
    return out


def from_pattern(bars: Bars, pattern: dict[str, Any]) -> list[dict[str, Any]]:
    key = pattern["dna"]["pattern_key"]
    out = []
    for occ in pattern.get("occurrences", []):
        i = occ["index"]
        out.append(
            {
                "annotation_id": _aid("pat", key, i),
                "kind": "hypothetical_signal",
                "ref": key,
                "label": pattern["dna"]["name"],
                "family": "pattern",
                "time": int(bars.t[i]),
                "index": i,
                "visible_from": occ["known_at"],
                "price": float(bars.close[i]),
                "direction": 0,
                "status": pattern["evidence_level"],
                "note": "research occurrence, not a trade",
            }
        )
    # The evidence label itself uses the whole sample.
    out.append(
        {
            "annotation_id": _aid("patlabel", key),
            "kind": "retrospective",
            "ref": key,
            "label": f"{pattern['dna']['name']}: {pattern['evidence_level']}",
            "family": "pattern",
            "time": int(bars.t[-1]),
            "index": len(bars) - 1,
            "visible_from": int(bars.t[-1]) + bars.step,
            "price": float(bars.close[-1]),
            "direction": 0,
            "status": pattern["evidence_level"],
        }
    )
    return out


def from_trades(bars: Bars, trades: list[dict[str, Any]], source: str) -> list[dict[str, Any]]:
    if source not in TRADE_SOURCES:
        raise AnnotationError("executed trades come only from a backtest or a paper record")
    out = []
    for tr in trades:
        i = int(tr["entry_index"])
        out.append(
            {
                "annotation_id": _aid("trade", source, tr.get("id"), i),
                "kind": "executed_trade",
                "ref": str(tr.get("id", i)),
                "label": f"{source} {'long' if tr['direction'] > 0 else 'short'}",
                "family": "trade",
                "time": int(bars.t[i]),
                "index": i,
                "visible_from": int(bars.t[i]) + bars.step,
                "price": float(tr.get("entry_price", bars.close[i])),
                "direction": int(tr["direction"]),
                "status": source,
                "source": source,
            }
        )
    return out


def outcome_labels(bars: Bars, events: list[EventRecord], horizon: int = 10) -> list[dict]:
    """Forward outcome of each event, marked retrospective."""
    a = atr(bars)
    end_visible = int(bars.t[-1]) + bars.step
    out = []
    for e in events:
        j = e.confirm + horizon
        if j >= len(bars) or not np.isfinite(a[e.confirm]) or a[e.confirm] <= 0:
            continue
        mv = (bars.close[j] - bars.close[e.confirm]) / a[e.confirm] * (e.direction or 1)
        out.append(
            {
                "annotation_id": _aid("outcome", e.event_id, horizon),
                "kind": "retrospective",
                "ref": e.event_id,
                "label": f"{e.name} +{horizon} bars: {mv:+.2f} ATR",
                "family": "outcome",
                "time": int(bars.t[j]),
                "index": j,
                "visible_from": max(end_visible, int(bars.t[j]) + bars.step),
                "price": float(bars.close[j]),
                "direction": 0,
                "status": "measured",
            }
        )
    return out


def verify_annotations(anns: list[dict[str, Any]]) -> list[str]:
    problems = []
    for a in anns:
        if a["kind"] not in KINDS:
            problems.append(f"{a['annotation_id']}: unknown kind {a['kind']}")
        if a["visible_from"] <= a["time"]:
            problems.append(f"{a['annotation_id']}: visible before its bar closed")
        if a["kind"] == "executed_trade" and a.get("source") not in TRADE_SOURCES:
            problems.append(f"{a['annotation_id']}: executed trade without a trade record")
        if (
            a["kind"] == "known_at_time"
            and a["family"] not in ("trade",)
            and a.get("index") is None
        ):
            problems.append(f"{a['annotation_id']}: no bar index")
    return problems


def visible_at(anns: list[dict[str, Any]], t: int) -> list[dict[str, Any]]:
    """What a replay may show at time ``t``: never retrospective marks."""
    return [a for a in anns if a["kind"] != "retrospective" and a["visible_from"] <= t]


def replay(
    bars: Bars, anns: list[dict[str, Any]], *, start: int = 0, step: int = 1, frames: int = 200
) -> list[dict[str, Any]]:
    out = []
    order = sorted(
        (a for a in anns if a["kind"] != "retrospective"), key=lambda a: a["visible_from"]
    )
    vis = np.array([a["visible_from"] for a in order], dtype=np.int64)
    for i in range(start, min(len(bars), start + frames * step), step):
        t = int(bars.t[i]) + bars.step
        k = int(np.searchsorted(vis, t, side="right"))
        out.append({"bar": i, "time": t, "visible": [a["annotation_id"] for a in order[:k]]})
    return out


def consistency_check(
    bars: Bars,
    detect: Callable[[Bars], list[EventRecord]],
    events: list[EventRecord],
    *,
    samples: int = 8,
    seed: int = 0,
) -> dict[str, Any]:
    """At sampled times t, events visible at t must be re-detected from the
    data available at t, with the same anchor and confirmation bars."""
    if not events:
        return {"checked": 0, "mismatches": [], "consistent": True}
    rng = np.random.default_rng(seed)
    times = np.sort(
        rng.choice([e.known_at for e in events], min(samples, len(events)), replace=False)
    )
    mismatches = []
    for t in times:
        cut = as_of(bars, int(t))
        again = {(e.name, e.index, e.confirm) for e in detect(cut)}
        shown = [e for e in events if e.known_at <= t]
        missing = [e.event_id for e in shown if (e.name, e.index, e.confirm) not in again]
        if missing:
            mismatches.append({"time": int(t), "missing": missing[:10], "count": len(missing)})
    return {"checked": int(len(times)), "mismatches": mismatches, "consistent": not mismatches}


def pattern_view(bars: Bars, pattern: dict[str, Any], horizon: int = 10) -> dict[str, Any]:
    a = atr(bars)
    paths, mfe, mae, finals, examples = [], [], [], [], []
    for occ in pattern.get("occurrences", []):
        i = occ["index"]
        if i + horizon >= len(bars) or not np.isfinite(a[i]) or a[i] <= 0:
            continue
        path = (bars.close[i : i + horizon + 1] - bars.close[i]) / a[i]
        paths.append(path.round(4).tolist())
        mfe.append(float((bars.high[i + 1 : i + horizon + 1].max() - bars.close[i]) / a[i]))
        mae.append(float((bars.close[i] - bars.low[i + 1 : i + horizon + 1].min()) / a[i]))
        finals.append(float(path[-1]))
        if len(examples) < 5:
            examples.append({"index": i, "window": [max(0, i - 30), i + horizon]})
    f = np.array(finals)
    return {
        "pattern_key": pattern["dna"]["pattern_key"],
        "occurrences": len(pattern.get("occurrences", [])),
        "paths_atr": paths[:100],
        "mean_path_atr": np.mean(paths, axis=0).round(4).tolist() if paths else [],
        "mfe_atr": {"median": float(np.median(mfe))} if mfe else {},
        "mae_atr": {"median": float(np.median(mae))} if mae else {},
        "outcome_distribution": {str(q): float(np.percentile(f, q)) for q in (10, 25, 50, 75, 90)}
        if len(f)
        else {},
        "examples": examples,
        "note": "paths use data after each occurrence: a research view, not a replay",
    }


def chart_payload(
    bars: Bars,
    events: list[EventRecord],
    anns: list[dict[str, Any]],
    *,
    start: int = 0,
    end: int | None = None,
) -> dict[str, Any]:
    end = len(bars) if end is None else min(end, len(bars))
    win = [a for a in anns if start <= a["index"] < end]
    return {
        "dataset": dataset_label(bars),
        "instrument": bars.instrument,
        "timeframe": bars.timeframe,
        "series": bars.series,
        "range": [start, end],
        "bars": {
            "t": bars.t[start:end].tolist(),
            "open": bars.open[start:end].tolist(),
            "high": bars.high[start:end].tolist(),
            "low": bars.low[start:end].tolist(),
            "close": bars.close[start:end].tolist(),
        },
        "annotations": win,
        "styles": STYLE,
        "events_hash": events_hash(events),
        "problems": verify_annotations(anns),
    }


def render_html(payload: dict[str, Any], findings: list[dict[str, Any]] | None = None) -> str:
    """Self-contained HTML (inline SVG and script; no network)."""
    b = payload["bars"]
    n = len(b["t"])
    width, height, pad = max(600, n * 6), 420, 30
    hi = max(b["high"]) if n else 1.0
    lo = min(b["low"]) if n else 0.0
    span = (hi - lo) or 1.0

    def y(v: float) -> float:
        return pad + (hi - v) / span * (height - 2 * pad)

    start = payload["range"][0]
    parts = []
    for k in range(n):
        x = 10 + k * 6
        up = b["close"][k] >= b["open"][k]
        col = "#2ca02c" if up else "#d62728"
        parts.append(
            f'<line x1="{x}" x2="{x}" y1="{y(b["high"][k]):.1f}" y2="{y(b["low"][k]):.1f}" '
            f'stroke="{col}"/><rect x="{x - 2}" width="4" '
            f'y="{y(max(b["open"][k], b["close"][k])):.1f}" '
            f'height="{max(1.0, abs(y(b["open"][k]) - y(b["close"][k]))):.1f}" fill="{col}"/>'
        )
    for a in payload["annotations"]:
        x = 10 + (a["index"] - start) * 6
        st = payload["styles"][a["kind"]]
        title = html.escape(f"{a['label']} [{a['kind']}] visible from {a['visible_from']}")
        parts.append(
            f'<circle class="ann k-{a["kind"]}" data-id="{a["annotation_id"]}" cx="{x}" '
            f'cy="{y(a["price"]):.1f}" r="4" fill="{st["colour"]}" fill-opacity="'
            f'{0.3 if "outline" in st["marker"] else 0.9}"><title>{title}</title></circle>'
        )
    legend = "".join(
        f'<li><label><input type="checkbox" checked data-kind="{k}"> '
        f'<span style="color:{v["colour"]}">&#9679;</span> {k}</label></li>'
        for k, v in payload["styles"].items()
    )
    flist = "".join(
        f'<li><a href="#" data-index="{f["index"]}">{html.escape(str(f["label"]))}</a></li>'
        for f in (findings or [])
    )
    meta = html.escape(
        f"{payload['instrument']} {payload['timeframe']} {payload['dataset']} "
        f"series={payload['series']} events_hash={payload['events_hash'][:16]}"
    )
    note = (
        '<p style="color:#b3261e">Synthetic series: this tests the pipeline and is not market '
        "research.</p>"
        if payload["series"] == "synthetic"
        else ""
    )
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>{meta}</title>
<style>body{{font-family:sans-serif;margin:12px}}#c{{overflow-x:auto;border:1px solid #ccc}}
.hidden{{display:none}}</style></head><body><p>{meta}</p>
{note}
<ul id="legend">{legend}</ul>
<div id="c"><svg width="{width}" height="{height}">{"".join(parts)}</svg></div>
<h3>Findings</h3><ul id="f">{flist}</ul>
<script>
document.querySelectorAll('#legend input').forEach(cb=>cb.addEventListener('change',()=>{{
 document.querySelectorAll('.k-'+cb.dataset.kind).forEach(e=>e.classList.toggle('hidden',!cb.checked));}}));
document.querySelectorAll('#f a').forEach(a=>a.addEventListener('click',ev=>{{ev.preventDefault();
 document.getElementById('c').scrollLeft=Math.max(0,(+a.dataset.index-{start})*6-200);}}));
</script></body></html>"""
