"""Trading API (Phase 13): ``/api/v1/trading``.

Paper trading, risk, strategy eligibility and the read-only MT5 bridge.

- **No live trading.** No route places a live order: this build has no order path to
  any broker. Live trading is refused by the settings validator. Every account here is
  a paper account.
- **Reads.** Reads are open, like the other research APIs.
- **Writes and controls.** Writes and controls are accepted only from loopback or
  THANOS_WORKFLOW_TRUSTED_NETWORKS until authentication exists (Module 13). They cover:
  - strategy registration and evaluation;
  - paper account controls;
  - risk profiles and kill switches;
  - symbol specifications;
  - terminal pairing.
- **The MT5 bridge route.** It additionally needs the HMAC signature of
  THANOS_MT5_BRIDGE_SECRET.
- **Nothing sensitive is returned.** No response contains a secret, a broker password or
  an internal connection detail. The account login is reduced to a keyed hash by the EA.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, Literal

import numpy as np
from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from ai.workflows.engine import EngineError
from app.api.v1.workflows import _trusted
from app.core.errors import AppError
from app.services.trading_runtime import TradingRuntime, ensure_workflows
from research.discovery.bars import BarsError
from research.discovery.data_quality import DataRejected
from research.discovery.datasets import DatasetError
from research.trading import VERSION, capabilities, lifecycle, simulator
from research.trading.contracts import PackageError
from research.trading.eligibility import EXPERIMENT_KIND, PAPER_KIND, REPLAY_KIND
from research.trading.mt5 import PROTOCOL, BridgeRefused
from research.trading.paper import report
from research.trading.risk import PROFILE_LIMITS, RiskConfigError
from research.trading.store import TradingError
from research.trading.validation import LADDER

router = APIRouter(prefix="/trading")
CONTROL = "trading controls are"
_BRIDGE_STATUS = {
    "bridge_not_configured": 503,
    "too_large": 413,
    "bad_signature": 401,
    "malformed": 400,
    "protocol_mismatch": 400,
    "unknown_terminal": 404,
    "not_paired": 403,
    "unknown_session": 409,
    "request_refused": 400,
    # Signature v2 (Phase 14)
    "stale_timestamp": 401,
    "unknown_key": 401,
    "revoked_key": 401,
    "expired_key": 401,
    "replay": 409,
    "terminal_mismatch": 403,
}
# Bridge refusals that are security events (the detector table decides
# when repeated events become an incident).
_BRIDGE_EVENTS = {
    "bad_signature": "invalid_signature",
    "stale_timestamp": "invalid_signature",
    "unknown_key": "invalid_signature",
    "expired_key": "invalid_signature",
    "revoked_key": "unexpected_terminal",
    "terminal_mismatch": "unexpected_terminal",
    "unknown_terminal": "unexpected_terminal",
    "replay": "replay",
}


@contextmanager
def _guard() -> Iterator[None]:
    try:
        yield
    except BridgeRefused as exc:
        raise AppError(exc.code, str(exc), _BRIDGE_STATUS.get(exc.code, 400)) from exc
    except PackageError as exc:
        raise AppError("invalid_package", str(exc), 422, {"reasons": exc.reasons}) from exc
    except RiskConfigError as exc:
        raise AppError("invalid_risk_profile", str(exc), 422) from exc
    except lifecycle.TransitionError as exc:
        raise AppError("invalid_transition", str(exc), 409) from exc
    except TradingError as exc:
        raise AppError("trading_rejected", str(exc), 409) from exc
    except DataRejected as exc:
        raise AppError("dataset_rejected", str(exc), 422) from exc
    except DatasetError as exc:
        raise AppError("unknown_dataset", str(exc), 404) from exc
    except (BarsError, ValueError, KeyError) as exc:
        raise AppError("invalid_request", str(exc), 400) from exc
    except EngineError as exc:
        raise AppError(exc.code, exc.message, exc.status_code, exc.details or None) from exc


def _rt(request: Request) -> TradingRuntime:
    rt = getattr(request.app.state, "trading", None)
    if rt is None:
        raise AppError(
            "trading_not_configured",
            "Paper trading and the MT5 bridge need THANOS_RESEARCH_DATA_PATH.",
            503,
        )
    return rt


def _workflows(request: Request) -> Any:
    wf = getattr(request.app.state, "workflows", None)
    if wf is None:
        raise AppError(
            "workflows_not_configured",
            "Paper accounts advance in the Phase 10 worker; set THANOS_WORKFLOW_URL or "
            "THANOS_DATABASE_URL and run the worker.",
            503,
        )
    with _guard():
        ensure_workflows(wf.engine)
    return wf


def _start_workflow(request: Request, rt: TradingRuntime, account_id: str, actor: str) -> str:
    wf = _workflows(request)
    a = rt.store.account(account_id)
    key = f"paper:{account_id}:{a['state']['cursor'] if a else 0}:{a['updated_at'] if a else 0}"
    with _guard():
        ex, _ = wf.engine.start(
            "trading.paper", {"account_id": account_id}, idempotency_key=key[:120], actor=actor
        )
        rt.store.update_account(account_id, workflow_run_id=str(ex["id"]))
    wf.kick()
    return str(ex["id"])


# ------------------------------------------------------------------ models
class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PackageIn(_In):
    package: dict[str, Any]


class EvaluateIn(_In):
    datasets: list[str] = Field(min_length=1, max_length=6)


class FeedIn(_In):
    type: Literal["dataset", "mt5"]
    dataset_id: str | None = Field(default=None, max_length=80)
    version: str | None = Field(default=None, max_length=40)
    terminal_id: str | None = Field(default=None, max_length=64)
    symbol: str | None = Field(default=None, max_length=32)
    timeframe: str | None = Field(default=None, max_length=4)


class AccountIn(_In):
    name: str = Field(min_length=1, max_length=80)
    package_version: str = Field(min_length=64, max_length=64)
    risk_profile: str = Field(min_length=3, max_length=80, description="profile_id@version")
    feed: FeedIn
    balance: float = Field(default=10_000.0, gt=0, le=1e9)
    seed: int = Field(default=0, ge=0, le=2**31 - 1)
    start_time: int | None = Field(default=None, ge=0)


class ProfileIn(_In):
    profile_id: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{1,40}$")
    limits: dict[str, float]
    reason: str = Field(min_length=3, max_length=2000)


class IntentIn(_In):
    direction: Literal[1, -1]
    entry: float = Field(gt=0)
    stop: float = Field(gt=0)
    target: float | None = Field(default=None, gt=0)
    volume: float = Field(gt=0)


class MarketIn(_In):
    bid: float | None = None
    ask: float | None = None
    as_of: float | None = None
    market_open: bool | None = None
    typical_spread: float | None = None


class RiskEvalIn(_In):
    profile: str = Field(min_length=3, max_length=80)
    account_id: str = Field(min_length=1, max_length=40)
    intent: IntentIn
    market: MarketIn


class KillIn(_In):
    scope: Literal["global", "account", "strategy"]
    target: str = Field(default="*", min_length=1, max_length=64)
    engaged: bool
    reason: str = Field(min_length=3, max_length=2000)


class SymbolSpecIn(_In):
    spec: dict[str, Any]
    reason: str = Field(min_length=3, max_length=2000)


class TerminalIn(_In):
    terminal_id: str = Field(min_length=1, max_length=64)


class RequestIn(_In):
    terminal_id: str = Field(min_length=1, max_length=64)
    type: Literal["bars", "ticks", "symbol", "depth"]
    symbol: str = Field(min_length=1, max_length=32)
    timeframe: str | None = Field(default=None, max_length=4)
    count: int = Field(default=1000, ge=1, le=5000)


class CompromiseIn(_In):
    reason: str = Field(min_length=3, max_length=2000)


class SimulateIn(_In):
    dataset: str = Field(min_length=3, max_length=130, description="dataset_id@version")
    signal_index: int = Field(ge=0)
    direction: Literal[1, -1]
    volume: float = Field(gt=0, le=1000)
    spread: float | Literal["observed"] = "observed"
    commission_per_lot: float = Field(default=0.0, ge=0)
    slippage_points: float = Field(default=0.0, ge=0)
    latency_ms: int = Field(default=0, ge=0, le=3_600_000)
    hold_bars: int = Field(default=20, ge=1, le=2000)
    stop_distance: float = Field(gt=0)
    target_distance: float | None = Field(default=None, gt=0)
    seed: int = Field(default=0, ge=0, le=2**31 - 1)


class ReviewIn(_In):
    note: str = Field(default="", max_length=2000)


# ------------------------------------------------------------------ status
@router.get("/status")
def status(request: Request) -> dict[str, Any]:
    rt = getattr(request.app.state, "trading", None)
    base = {
        "module": "trading",
        "version": VERSION,
        "live_trading": "disabled",
        "live_trading_reason": "hard-disabled in this build: no order path to any broker",
        "mode": "paper_only",
        "ladder": list(LADDER),
        "capability_levels": list(capabilities.LEVELS),
        "risk_limits": sorted(PROFILE_LIMITS),
    }
    if rt is None:
        return base | {"status": "not_configured", "reason": "THANOS_RESEARCH_DATA_PATH is not set"}
    with _guard():
        accounts = rt.store.accounts(500)
        return base | {
            "status": "ready",
            "mt5": rt.bridge.status(),
            "paper_accounts": {
                s: sum(1 for a in accounts if a["status"] == s)
                for s in sorted({a["status"] for a in accounts})
            },
            "max_paper_accounts": rt.max_accounts,
            "strategies": len(rt.store.packages(limit=1000)),
            "kill_switch": rt.store.kill_state(),
            "journal": rt.store.verify_journal(),
            "workflows": "configured"
            if getattr(request.app.state, "workflows", None) is not None
            else "not_configured",
        }


# ------------------------------------------------------------------ MT5 bridge
@router.get("/mt5/status")
def mt5_status(request: Request) -> dict[str, Any]:
    rt = _rt(request)
    with _guard():
        return rt.bridge.status()


@router.post("/mt5/bridge")
async def mt5_bridge(request: Request) -> dict[str, Any]:
    _trusted(request, "MT5 bridge messages are")
    rt = _rt(request)
    body = await request.body()
    try:
        with _guard():
            return rt.bridge.ingest(body, request.headers.get("x-thanos-signature"))
    except AppError as exc:
        kind = _BRIDGE_EVENTS.get(exc.code)
        sec = getattr(request.app.state, "security", None)
        if kind and sec is not None:
            client = request.client.host if request.client else "unknown"
            sec.record(
                kind,
                subject=f"mt5:{client}",
                actor="bridge",
                request_id=str(getattr(request.state, "request_id", "")),
                detail={"code": exc.code},
            )
        raise


@router.post("/mt5/connect")
def mt5_connect(body: TerminalIn, request: Request) -> dict[str, Any]:
    actor = _trusted(request, CONTROL)
    rt = _rt(request)
    with _guard():
        rt.bridge.pair(body.terminal_id, f"api:{actor}")
        return rt.bridge.terminal_view(body.terminal_id)


@router.post("/mt5/disconnect")
def mt5_disconnect(body: TerminalIn, request: Request) -> dict[str, Any]:
    actor = _trusted(request, CONTROL)
    rt = _rt(request)
    with _guard():
        rt.bridge.unpair(body.terminal_id, f"api:{actor}")
        return rt.bridge.terminal_view(body.terminal_id)


@router.post("/mt5/requests")
def mt5_request(body: RequestIn, request: Request) -> dict[str, Any]:
    actor = _trusted(request, CONTROL)
    rt = _rt(request)
    params: dict[str, Any] = {"symbol": body.symbol, "count": body.count}
    if body.timeframe:
        params["timeframe"] = body.timeframe
    with _guard():
        req = rt.bridge.request(body.terminal_id, body.type, params)
        rt.store.journal("mt5.request", body.terminal_id, req, f"api:{actor}")
        return req


def _terminal(rt: TradingRuntime, terminal_id: str | None) -> dict[str, Any]:
    if terminal_id is None:
        terms = rt.store.terminals()
        if not terms:
            raise AppError("no_terminal", "no MT5 terminal has connected", 404)
        terminal_id = max(terms, key=lambda t: t["last_message_at"] or 0)["terminal_id"]
    return rt.bridge.terminal_view(terminal_id)


@router.get("/mt5/terminals/{terminal_id}")
def mt5_terminal(terminal_id: str, request: Request) -> dict[str, Any]:
    rt = _rt(request)
    with _guard():
        return rt.bridge.terminal_view(terminal_id)


@router.get("/mt5/account")
def mt5_account(request: Request, terminal_id: str | None = None) -> dict[str, Any]:
    rt = _rt(request)
    with _guard():
        v = _terminal(rt, terminal_id)
    return {
        "terminal_id": v["terminal_id"],
        "connection": v["connection"],
        "account": v["account"],
        "note": "read-only; a missing field is unavailable, never zero",
    }


@router.get("/mt5/symbols")
def mt5_symbols(request: Request, terminal_id: str | None = None) -> dict[str, Any]:
    rt = _rt(request)
    with _guard():
        v = _terminal(rt, terminal_id)
    return {"terminal_id": v["terminal_id"], "symbols": v["symbols"]}


@router.get("/mt5/positions")
def mt5_positions(request: Request, terminal_id: str | None = None) -> dict[str, Any]:
    rt = _rt(request)
    with _guard():
        v = _terminal(rt, terminal_id)
    return {
        "terminal_id": v["terminal_id"],
        "positions": v["positions"],
        "orders": v["orders"],
        "note": "broker positions are shown read-only; THANOS never modifies them",
    }


@router.get("/mt5/market-data")
def mt5_market_data(
    request: Request, terminal_id: str | None = None, symbol: str | None = None
) -> dict[str, Any]:
    rt = _rt(request)
    with _guard():
        v = _terminal(rt, terminal_id)
        out = {
            "terminal_id": v["terminal_id"],
            "quotes": v["quotes"],
            "bars": v["bars"],
            "ticks": v["ticks"],
            "depth": v["depth"],
            "semantics": {
                "tick_volume": "number of price changes, not traded volume",
                "depth": "this broker's displayed book, not the whole market",
            },
        }
        if symbol:
            out["recent_ticks"] = rt.bridge.ticks(v["terminal_id"], symbol)[-200:]
        return out


@router.get("/mt5/messages")
def mt5_messages(
    request: Request, terminal_id: str | None = None, limit: int = Query(100, ge=1, le=500)
) -> list[dict[str, Any]]:
    rt = _rt(request)
    with _guard():
        return rt.store.messages(terminal_id, limit)


# ------------------------------------------------------------------ strategies
@router.get("/strategies")
def strategies(request: Request, limit: int = Query(100, ge=1, le=500)) -> list[dict[str, Any]]:
    rt = _rt(request)
    with _guard():
        return rt.store.packages(limit=limit)


@router.post("/strategies", status_code=201)
def register_strategy(body: PackageIn, request: Request) -> dict[str, Any]:
    actor = _trusted(request, CONTROL)
    rt = _rt(request)
    with _guard():
        pkg, created = rt.eligibility.register(body.package, f"api:{actor}")
    return pkg | {"created": created, "state": rt.store.eligibility_state(pkg["version"])}


def _package(rt: TradingRuntime, version: str) -> dict[str, Any]:
    pkg = rt.store.package(version)
    if pkg is None:
        raise AppError("unknown_strategy", f"no package version {version}", 404)
    return pkg


@router.get("/strategies/{version}")
def strategy(version: str, request: Request) -> dict[str, Any]:
    rt = _rt(request)
    with _guard():
        pkg = _package(rt, version)
        return pkg | {
            "state": rt.store.eligibility_state(version),
            "eligibility": rt.store.eligibility(version),
        }


@router.get("/strategies/{version}/eligibility")
def strategy_eligibility(version: str, request: Request) -> dict[str, Any]:
    rt = _rt(request)
    with _guard():
        _package(rt, version)
        return {
            "version": version,
            "state": rt.store.eligibility_state(version),
            "ladder": list(LADDER),
            "events": rt.store.eligibility(version),
            "note": "no state grants permission to trade live",
        }


@router.get("/strategies/{version}/versions")
def strategy_versions(version: str, request: Request) -> list[dict[str, Any]]:
    rt = _rt(request)
    with _guard():
        pkg = _package(rt, version)
        rows = rt.store.packages(strategy_id=pkg["strategy_id"], limit=500)
        return [
            {
                "version": r["version"],
                "parent_version": r["parent_version"],
                "name": r["name"],
                "created_at": r["created_at"],
                "state": rt.store.eligibility_state(r["version"]),
            }
            for r in rows
        ]


@router.post("/strategies/{version}/evaluate")
def evaluate_strategy(version: str, body: EvaluateIn, request: Request) -> dict[str, Any]:
    actor = _trusted(request, CONTROL)
    rt = _rt(request)
    with _guard():
        _package(rt, version)
        return rt.eligibility.evaluate(version, body.datasets, actor=f"api:{actor}")


@router.get("/experiments")
def experiments(
    request: Request, kind: str | None = None, limit: int = Query(100, ge=1, le=500)
) -> list[dict[str, Any]]:
    rt = _rt(request)
    kinds = [kind] if kind else [EXPERIMENT_KIND, REPLAY_KIND, PAPER_KIND]
    if any(k not in (EXPERIMENT_KIND, REPLAY_KIND, PAPER_KIND) for k in kinds):
        raise AppError("invalid_request", "kind must be a trading experiment kind", 400)
    with _guard():
        rows = [r for k in kinds for r in rt.research.experiments(kind=k, limit=limit)]
    return sorted(rows, key=lambda r: r["created_at"], reverse=True)[:limit]


@router.post("/experiments/{experiment_id}/replay")
def replay_experiment(experiment_id: str, request: Request) -> dict[str, Any]:
    actor = _trusted(request, CONTROL)
    rt = _rt(request)
    with _guard():
        return rt.eligibility.replay(experiment_id, f"api:{actor}")


@router.get("/holdout/reservations")
def reservations(request: Request) -> list[dict[str, Any]]:
    rt = _rt(request)
    with _guard():
        return rt.store.reservations(500)


@router.post("/holdout/reservations/{reservation_id}/compromise")
def compromise(reservation_id: str, body: CompromiseIn, request: Request) -> dict[str, Any]:
    actor = _trusted(request, CONTROL)
    rt = _rt(request)
    with _guard():
        if rt.store.reservation(reservation_id) is None:
            raise AppError("unknown_reservation", reservation_id, 404)
        rt.store.record_holdout_access(
            reservation_id,
            version="operator",
            strategy_id="operator",
            purpose="declared compromised",
            outcome="compromised",
            detail={"reason": body.reason, "actor": f"api:{actor}"},
        )
        return rt.store.reservation(reservation_id) or {}


@router.get("/capabilities")
def dataset_capabilities(request: Request, dataset: str) -> dict[str, Any]:
    rt = _rt(request)
    with _guard():
        bars, declared = rt.load(dataset)
        return {"dataset": dataset, "declared_types": declared} | capabilities.of_bars(
            bars, declared
        )


# ------------------------------------------------------------------ symbols
@router.get("/symbols")
def symbol_specs(request: Request) -> list[dict[str, Any]]:
    rt = _rt(request)
    with _guard():
        return rt.store.symbol_specs()


@router.post("/symbols")
def save_symbol(body: SymbolSpecIn, request: Request) -> dict[str, Any]:
    actor = _trusted(request, CONTROL)
    rt = _rt(request)
    with _guard():
        return rt.store.save_symbol_spec(body.spec, reason=body.reason, actor=f"api:{actor}")


# ------------------------------------------------------------------ paper
def _account(rt: TradingRuntime, account_id: str) -> dict[str, Any]:
    a = rt.store.account(account_id)
    if a is None:
        raise AppError("unknown_account", f"no paper account {account_id}", 404)
    return a


def _account_view(a: dict[str, Any]) -> dict[str, Any]:
    st = a["state"]
    return {k: v for k, v in a.items() if k != "state"} | {
        "cursor": st["cursor"],
        "balance": st["balance"],
        "equity": st["equity"],
        "max_drawdown": st["max_drawdown"],
        "open_positions": len(st["open"]),
        "pending_orders": len(st["pending"]),
        "closed_trades": st["closed"],
        "halted_reason": st.get("halted_reason"),
        "last_bar_time": st.get("last_bar_time"),
    }


@router.get("/paper/accounts")
def paper_accounts(request: Request) -> list[dict[str, Any]]:
    rt = _rt(request)
    with _guard():
        return [_account_view(a) for a in rt.store.accounts(200)]


@router.post("/paper/accounts", status_code=201)
def create_paper_account(body: AccountIn, request: Request) -> dict[str, Any]:
    actor = _trusted(request, CONTROL)
    rt = _rt(request)
    feed = body.feed.model_dump(exclude_none=True)
    need = (
        ("dataset_id", "version")
        if body.feed.type == "dataset"
        else (
            "terminal_id",
            "symbol",
            "timeframe",
        )
    )
    if any(k not in feed for k in need):
        raise AppError("invalid_request", f"a {body.feed.type} feed needs {list(need)}", 400)
    with _guard():
        a = rt.create_account(
            name=body.name,
            package_version=body.package_version,
            risk_profile=body.risk_profile,
            feed=feed,
            balance=body.balance,
            seed=body.seed,
            start_time=body.start_time,
            actor=f"api:{actor}",
        )
    return _account_view(a)


def _scope(rt: TradingRuntime, account_id: str | None) -> list[dict[str, Any]]:
    if account_id:
        return [_account(rt, account_id)]
    return rt.store.accounts(200)


@router.get("/paper/positions")
def all_paper_positions(request: Request, account_id: str | None = None) -> dict[str, Any]:
    rt = _rt(request)
    with _guard():
        rows = [
            p | {"account_id": a["account_id"]}
            for a in _scope(rt, account_id)
            for p in a["state"]["open"]
        ]
    return {"mode": "paper", "positions": rows}


@router.get("/paper/orders")
def all_paper_orders(request: Request, account_id: str | None = None) -> dict[str, Any]:
    rt = _rt(request)
    with _guard():
        rows = [
            o | {"account_id": a["account_id"]}
            for a in _scope(rt, account_id)
            for o in a["state"]["pending"]
        ]
    return {"mode": "paper", "pending": rows}


@router.get("/paper/trades")
def all_paper_trades(
    request: Request,
    account_id: str | None = None,
    state: str | None = None,
    limit: int = Query(200, ge=1, le=2000),
) -> list[dict[str, Any]]:
    rt = _rt(request)
    with _guard():
        if account_id:
            _account(rt, account_id)
        return rt.store.trades(account_id=account_id, state=state, limit=limit)


@router.get("/paper/accounts/{account_id}")
def paper_account(account_id: str, request: Request) -> dict[str, Any]:
    rt = _rt(request)
    with _guard():
        a = _account(rt, account_id)
        trades = rt.store.trades(account_id=account_id, limit=100_000)
        return _account_view(a) | {"report": report(a, trades)}


@router.post("/paper/accounts/{account_id}/review")
def review_paper_account(account_id: str, body: ReviewIn, request: Request) -> dict[str, Any]:
    actor = _trusted(request, CONTROL)
    rt = _rt(request)
    with _guard():
        a = _account(rt, account_id)
        trades = rt.store.trades(account_id=account_id, limit=100_000)
        out = rt.eligibility.review_paper(a, trades, f"api:{actor}")
        out["state"] = rt.store.eligibility_state(a["package_version"])
        return out


@router.post("/paper/accounts/{account_id}/{action}")
def control_paper_account(account_id: str, action: str, request: Request) -> dict[str, Any]:
    if action not in ("start", "pause", "resume", "stop"):
        raise AppError("unknown_action", "action must be start, pause, resume or stop", 404)
    actor = _trusted(request, CONTROL)
    rt = _rt(request)
    if action in ("start", "resume"):
        _workflows(request)  # refuse before changing state if no worker can run it
    with _guard():
        a = rt.control(account_id, action, f"api:{actor}")
    out = _account_view(a)
    if action in ("start", "resume"):
        out["workflow_execution_id"] = _start_workflow(request, rt, account_id, f"api:{actor}")
    return out


@router.get("/paper/accounts/{account_id}/positions")
def paper_positions(account_id: str, request: Request) -> dict[str, Any]:
    rt = _rt(request)
    with _guard():
        a = _account(rt, account_id)
    return {"account_id": account_id, "mode": "paper", "positions": a["state"]["open"]}


@router.get("/paper/accounts/{account_id}/orders")
def paper_orders(account_id: str, request: Request) -> dict[str, Any]:
    rt = _rt(request)
    with _guard():
        a = _account(rt, account_id)
    return {"account_id": account_id, "mode": "paper", "pending": a["state"]["pending"]}


@router.get("/paper/accounts/{account_id}/trades")
def paper_trades(
    account_id: str,
    request: Request,
    state: str | None = None,
    limit: int = Query(200, ge=1, le=2000),
) -> list[dict[str, Any]]:
    rt = _rt(request)
    with _guard():
        _account(rt, account_id)
        return rt.store.trades(account_id=account_id, state=state, limit=limit)


@router.get("/trades/{trade_id}")
def trade(trade_id: str, request: Request) -> dict[str, Any]:
    rt = _rt(request)
    with _guard():
        hist = rt.store.trade_history(trade_id)
    if not hist:
        raise AppError("unknown_trade", trade_id, 404)
    return {
        "trade_id": trade_id,
        "mode": "paper",
        "history": hist,
        "legal_path": lifecycle.path_ok([h["state"] for h in hist]),
    }


# ------------------------------------------------------------------ risk
@router.get("/risk/profiles")
def risk_profiles(request: Request) -> dict[str, Any]:
    rt = _rt(request)
    with _guard():
        return {
            "profiles": rt.store.risk_profiles(),
            "required_limits": {k: list(v) for k, v in PROFILE_LIMITS.items()},
            "note": "every limit is required; a missing limit rejects every order",
        }


@router.post("/risk/profiles", status_code=201)
def save_risk_profile(body: ProfileIn, request: Request) -> dict[str, Any]:
    actor = _trusted(request, CONTROL)
    rt = _rt(request)
    with _guard():
        return rt.risk.save_profile(body.profile_id, body.limits, body.reason, f"api:{actor}")


@router.post("/risk/evaluate")
def risk_evaluate(body: RiskEvalIn, request: Request) -> dict[str, Any]:
    _trusted(request, CONTROL)
    rt = _rt(request)
    with _guard():
        return rt.risk.evaluate(
            body.profile,
            body.account_id,
            body.intent.model_dump(),
            body.market.model_dump(),
        )


@router.get("/risk/exposure")
def risk_exposure(request: Request, account_id: str) -> dict[str, Any]:
    rt = _rt(request)
    with _guard():
        return rt.risk.exposure(account_id)


@router.get("/kill-switch")
def kill_switch(request: Request) -> dict[str, Any]:
    rt = _rt(request)
    with _guard():
        return rt.store.kill_state()


@router.post("/kill-switch")
def set_kill_switch(body: KillIn, request: Request) -> dict[str, Any]:
    actor = _trusted(request, CONTROL)
    rt = _rt(request)
    target = "*" if body.scope == "global" else body.target
    if not body.engaged:
        # Engaging is an operator action; releasing needs its own permission.
        who = getattr(request.state, "principal", None)
        if who is None or not who.can("trading:kill_release"):
            raise AppError("forbidden", "releasing a kill switch needs trading:kill_release", 403)
    with _guard():
        out = rt.store.set_kill(body.scope, target, body.engaged, body.reason, f"api:{actor}")
    sec = getattr(request.app.state, "security", None)
    if sec is not None:
        sec.record(
            "kill_switch_change",
            subject=f"trading:{body.scope}:{target}",
            actor=str(actor),
            detail={"engaged": body.engaged},
            severity="medium" if not body.engaged else "low",
        )
    return out


# ------------------------------------------------------------------ execution
@router.post("/execution/simulate")
def simulate(body: SimulateIn, request: Request) -> dict[str, Any]:
    """One simulated entry and exit on stored bars. Nothing is recorded as
    a trade and nothing reaches a broker."""
    rt = _rt(request)
    with _guard():
        bars, _ = rt.load(body.dataset)
        spec = rt.spec_for(bars.instrument)
        if spec is None:
            raise AppError("no_symbol_spec", f"no symbol specification for {bars.instrument}", 409)
        if body.signal_index >= len(bars) - 1:
            raise AppError("invalid_request", "signal_index must leave a later bar", 400)
        asm = simulator.ExecutionAssumptions(
            spread=body.spread,
            commission_per_lot=body.commission_per_lot,
            slippage_points=body.slippage_points,
            latency_ms=body.latency_ms,
        )
        rng = np.random.default_rng([body.seed, body.signal_index])
        fill = simulator.fill_bar(
            body.direction, body.volume, bars, body.signal_index, spec, asm, rng
        )
        out: dict[str, Any] = {
            "mode": "simulation",
            "assumptions": asm.to_dict(),
            "fill": fill,
            "limitations": list(simulator.CANDLE_LIMITATIONS),
        }
        if fill["status"] not in ("filled", "partially_filled"):
            return out
        d, entry, i0 = body.direction, fill["price"], fill["index"]
        pos = {
            "direction": d,
            "entry_index": i0,
            "entry_price": entry,
            "entry_spread": fill["spread"],
            "stop": entry - d * body.stop_distance,
            "target": None if body.target_distance is None else entry + d * body.target_distance,
            "max_bars": body.hold_bars,
        }
        for i in range(i0, len(bars)):
            hit = simulator.check_exit(pos, bars, i, spec, asm)
            if hit is not None:
                gross = simulator.pnl(d, entry, hit[0], fill["volume"], spec)
                out["exit"] = {
                    "index": i,
                    "time": int(bars.t[i]),
                    "price": hit[0],
                    "reason": hit[1],
                    "gross_pnl": gross,
                    "net_pnl": gross - 2 * fill["commission"],
                }
                break
        else:
            out["exit"] = {"reason": "no exit before the end of the data"}
        return out


# ------------------------------------------------------------------ journal
@router.get("/journal")
def journal(
    request: Request,
    kind: str | None = None,
    subject: str | None = None,
    limit: int = Query(100, ge=1, le=1000),
) -> dict[str, Any]:
    rt = _rt(request)
    with _guard():
        return {
            "entries": rt.store.journal_entries(kind=kind, subject=subject, limit=limit),
            "integrity": rt.store.verify_journal(),
        }


@router.get("/protocol")
def protocol() -> dict[str, Any]:
    from research.trading.mt5 import KINDS, REQUEST_TYPES

    return {
        "protocol": PROTOCOL,
        "kinds": list(KINDS),
        "request_types": list(REQUEST_TYPES),
        "order_messages": [],
        "signature_header": "X-Thanos-Signature",
        "document": "docs/MT5_BRIDGE_PROTOCOL.md",
    }
