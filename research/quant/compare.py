"""Experiment comparison and research reports.

Two experiments are compared side by side only when their inputs agree on
what matters for the comparison; every disagreement is listed, and an
incompatible comparison is stored with ``compatible = false`` instead of
being refused silently or ranked.
"""

from __future__ import annotations

from typing import Any

from research.quant.store import QuantStore

MAX_COMPARE = 6
HEADLINE = (
    "net_return",
    "gross_return",
    "sharpe",
    "sortino",
    "max_drawdown",
    "profit_factor",
    "win_rate",
    "expectancy_r",
    "trades",
)


class CompareError(ValueError):
    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code


def _latest_result(store: QuantStore, experiment_id: str) -> dict[str, Any] | None:
    for run in store.runs(experiment_id):
        res = store.result(run["run_id"])
        if res is not None:
            return res
    return None


def compatibility(exps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    issues = []
    base = exps[0]["spec"]
    base_ds = {(d["instrument"], d["timeframe"]): d for d in base["resolved_datasets"]}
    for e in exps[1:]:
        s = e["spec"]
        eid = e["experiment_id"]
        ds = {(d["instrument"], d["timeframe"]): d for d in s["resolved_datasets"]}
        if set(ds) != set(base_ds):
            issues.append(
                {
                    "experiment_id": eid,
                    "field": "instruments_timeframes",
                    "detail": f"{sorted(ds)} vs {sorted(base_ds)}",
                }
            )
        for key, d in ds.items():
            other = base_ds.get(key)
            if other and other["content_hash"] != d["content_hash"]:
                issues.append(
                    {
                        "experiment_id": eid,
                        "field": "dataset_version",
                        "detail": f"{key}: {d['dataset_id']}@{d['version']} vs "
                        f"{other['dataset_id']}@{other['version']}",
                    }
                )
        if s["execution"] != base["execution"]:
            issues.append(
                {
                    "experiment_id": eid,
                    "field": "execution_assumptions",
                    "detail": f"{s['execution']} vs {base['execution']}",
                }
            )
        if s["split"] != base["split"] or s["walk_forward_windows"] != base["walk_forward_windows"]:
            issues.append(
                {
                    "experiment_id": eid,
                    "field": "evaluation_windows",
                    "detail": "train/validation/test split or walk-forward windows differ",
                }
            )
        if s["kind"] != base["kind"]:
            issues.append(
                {"experiment_id": eid, "field": "kind", "detail": f"{s['kind']} vs {base['kind']}"}
            )
        if e["code_version"] != exps[0]["code_version"]:
            issues.append(
                {
                    "experiment_id": eid,
                    "field": "code_version",
                    "detail": f"{e['code_version']} vs {exps[0]['code_version']}",
                    "severity": "warning",
                }
            )
    return issues


def compare(store: QuantStore, experiment_ids: list[str]) -> dict[str, Any]:
    ids = list(dict.fromkeys(experiment_ids))
    if not 2 <= len(ids) <= MAX_COMPARE:
        raise CompareError(
            "invalid_comparison", f"between 2 and {MAX_COMPARE} experiments are required"
        )
    exps = []
    for eid in ids:
        e = store.experiment(eid)
        if e is None:
            raise CompareError("unknown_experiment", f"no experiment {eid}", 404)
        exps.append(e)
    issues = compatibility(exps)
    blocking = [i for i in issues if i.get("severity") != "warning"]
    rows = []
    for e in exps:
        res = _latest_result(store, e["experiment_id"])
        if res is None:
            rows.append(
                {"experiment_id": e["experiment_id"], "name": e["name"], "status": "no_result"}
            )
            continue
        units = [u for u in res["record"]["units"] if u.get("type") == "backtest"]
        rows.append(
            {
                "experiment_id": e["experiment_id"],
                "name": e["name"],
                "kind": e["kind"],
                "config_hash": e["config_hash"],
                "repeat_of": e["repeat_of"],
                "result_hash": res["result_hash"],
                "evidence": {
                    k: res["record"]["evaluation"][k]
                    for k in ("weakest_label", "strongest_label", "tradability")
                },
                "units": [
                    {
                        "dataset": u["dataset"],
                        "strategy": u["strategy"],
                        "window": u["window"],
                        "params": u["params"],
                        **{k: u["performance"].get(k) for k in HEADLINE},
                    }
                    for u in units
                ],
            }
        )
    repeats = [e["experiment_id"] for e in exps if e["repeat_of"] in ids]
    record = {
        "experiment_ids": ids,
        "compatible": not blocking,
        "issues": issues,
        "rows": rows,
        "repeats_in_set": repeats,
        "note": (
            "side-by-side only; no ranking is produced. A repeat of another experiment in the set "
            "is a reproducibility check, not independent evidence"
            if not blocking
            else "inputs differ: the numbers are shown for reference and must not be "
            "compared directly"
        ),
    }
    cid = store.add_comparison(ids, not blocking, record)
    out = store.comparison(cid)
    assert out is not None
    return out


def report(store: QuantStore, datasets_meta: dict[str, Any], experiment_id: str) -> dict[str, Any]:
    """Everything a reader needs to judge and reproduce one experiment."""
    exp = store.experiment(experiment_id)
    if exp is None:
        raise CompareError("unknown_experiment", f"no experiment {experiment_id}", 404)
    res = _latest_result(store, experiment_id)
    spec = exp["spec"]
    sources = []
    for d in spec["resolved_datasets"]:
        prov = store.provenance(d["dataset_id"], d["version"])
        qa = store.latest_assessment(d["dataset_id"], d["version"])
        sources.append(
            {
                "dataset": f"{d['dataset_id']}@{d['version']}",
                "dataset_hash": d["content_hash"],
                "instrument": d["instrument"],
                "timeframe": d["timeframe"],
                "source": d["source"],
                "provider": prov["provider_id"] if prov else None,
                "raw_hash": prov["raw_hash"] if prov else None,
                "acquisition_id": prov["acquisition_id"] if prov else None,
                "quality_state": qa["state"] if qa else None,
                "quality_warnings": [
                    f["rule_id"]
                    for f in (qa or {}).get("findings", [])
                    if f["severity"] in ("warning", "critical")
                ],
                "manifest": datasets_meta.get(f"{d['dataset_id']}@{d['version']}"),
            }
        )
    limitations = [
        "historical simulation only; no paper or live execution",
        "fills are simulated by the Phase 08 backtester at the next bar open with the stated costs",
        "tradability (capacity, market impact, venue rules) is not assessed",
    ]
    if spec["execution"]["spread"] is not None:
        limitations.append("a fixed spread assumption replaces observed spreads")
    if any(s["provider"] == "binance" for s in sources):
        limitations.append("Binance klines are trade prices; no bid/ask or spread data")
    if any(s["provider"] == "kraken" for s in sources):
        limitations.append("Kraken bars are trade prices on one venue; no bid/ask or spread data")
    if any(s["provider"] == "dukascopy" for s in sources):
        limitations.append("Dukascopy candles are BID prices only")
    return {
        "experiment_id": experiment_id,
        "name": exp["name"],
        "kind": exp["kind"],
        "description": spec.get("description", ""),
        "hypothesis": spec.get("hypothesis", ""),
        "sources": sources,
        "code_version": exp["code_version"],
        "config_hash": exp["config_hash"],
        "parameters": {
            "strategies": [
                {"name": s["name"], "fingerprint": s["fingerprint"], "spec": s["spec"]}
                for s in spec["strategies"]
            ],
            "parameter_grid": spec["parameter_grid"],
            "execution": spec["execution"],
            "split": spec["split"],
            "walk_forward_windows": spec["walk_forward_windows"],
            "seed": spec["seed"],
            "monte_carlo_runs": spec["monte_carlo_runs"],
        },
        "result": None
        if res is None
        else {
            "run_id": res["run_id"],
            "result_hash": res["result_hash"],
            "hash_verified": res["hash_verified"],
            "environment": res["environment"],
            "statistics": res["record"]["evaluation"],
            "units": res["record"]["units"],
            "warnings": res["record"]["warnings"],
            "reproducibility": res["record"]["reproducibility"],
        },
        "repeat_of": exp["repeat_of"],
        "limitations": limitations,
        "status": "no_result" if res is None else "complete",
    }
