"""Trading wiring (Phase 13): eligibility, paper trading, risk and the MT5
bridge over the research database and dataset store.

- **Storage.** The ``trading_*`` tables live in the research database, next to the
  Phase 08-12 tables (Alembic ``0008_trading``).
- **Experiments.** Experiments and negative knowledge go to the Phase 08 registry.
- **Paper accounts.** Paper accounts advance in the Phase 10 worker through the built-in
  workflow ``trading.paper``. Its one task, ``trading.paper.run``, holds the
  ``paper_trading`` permission. That permission reaches only the simulator: it has no
  broker access.
- **Live trading.** Nothing here can place a live order. This build has no order path to
  any broker, and the settings refuse ``THANOS_LIVE_TRADING_ENABLED=true``.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from app.config.settings import Settings
from app.services.discovery_runtime import DiscoveryRuntime
from app.services.mt5_runtime import (
    build_bridge,
    latest_version,
    mt5_dataset_id,
    spec_from_terminals,
)
from app.services.risk_runtime import RiskRuntime
from research.discovery.bars import Bars
from research.discovery.datasets import DatasetError, DatasetStore
from research.quant.providers import default_providers
from research.trading import capabilities, risk
from research.trading.contracts import SymbolSpec
from research.trading.eligibility import Eligibility
from research.trading.governance import GovernanceBlocked, TradingGovernance
from research.trading.mt5 import Bridge
from research.trading.paper import PaperEngine, initial_state
from research.trading.store import TradingError, TradingStore

STEP_TIMEOUT_S = 120.0
ACTIVE = ("running", "paused", "created")

PAPER_WORKFLOW: dict[str, Any] = {
    "id": "trading.paper",
    "name": "Paper trading account",
    "description": "Built in (Phase 13). Advances one paper account bar by bar through the "
    "risk engine and the execution simulator. Never sends a broker order.",
    "input_schema": {"account_id": {"type": "string", "max_length": 40}},
    "steps": [
        {
            "id": "paper",
            "type": "task",
            "task": "trading.paper.run",
            "inputs": {"account_id": "$input.account_id"},
            "timeout_s": STEP_TIMEOUT_S,
            "retry": {"max_attempts": 3, "retry_on": ["timeout", "database", "worker_lost"]},
        }
    ],
    "outputs": {"account": "$steps.paper.output"},
    "timeout_s": STEP_TIMEOUT_S,
}


@dataclass
class TradingRuntime:
    store: TradingStore
    research: Any  # Phase 08 ResearchStore (IntelligenceStore)
    datasets: DatasetStore
    bridge: Bridge
    eligibility: Eligibility
    paper: PaperEngine
    risk: RiskRuntime
    max_accounts: int
    batch_bars: int
    batch_seconds: float
    # Phase 14: independent policy check before create, start, resume, step.
    governance: TradingGovernance | None = None

    # ------------------------------------------------------------ data
    @staticmethod
    def split(label: str) -> tuple[str, str]:
        if "@" not in label:
            raise TradingError(f"dataset label {label!r} must be dataset_id@version")
        did, ver = label.split("@", 1)
        return did, ver

    def load(self, label: str) -> tuple[Bars, list[str] | None]:
        did, ver = self.split(label)
        bars = self.datasets.load(did, ver)
        return bars, declared_types(bars)

    def end_of(self, label: str) -> int | None:
        try:
            did, ver = self.split(label)
            end = self.datasets.get(did, ver).manifest.get("end")
        except (TradingError, DatasetError):
            return None
        return int(end) if end is not None else None

    def spec_for(self, symbol: str) -> SymbolSpec | None:
        """Fresh MT5 terminal data first, then the operator-declared spec."""
        spec = spec_from_terminals(self.bridge, self.store, symbol)
        if spec is not None:
            return spec
        rec = self.store.symbol_spec(symbol)
        if rec is None:
            return None
        spec = SymbolSpec.from_dict(rec["spec"])
        return None if spec.missing() else spec

    def load_feed(self, feed: dict[str, Any]) -> Bars:
        if feed["type"] == "dataset":
            return self.datasets.load(feed["dataset_id"], feed["version"])
        if feed["type"] == "mt5":
            did = mt5_dataset_id(feed["terminal_id"], feed["symbol"], feed["timeframe"])
            row = latest_version(self.datasets, did)
            if row is None:
                raise TradingError(f"no MT5 bars stored yet for {did}")
            return self.datasets.load(did, row["version"])
        raise TradingError(f"unknown feed type {feed['type']}")

    # --------------------------------------------------------- accounts
    def create_account(
        self,
        *,
        name: str,
        package_version: str,
        risk_profile: str,
        feed: dict[str, Any],
        balance: float,
        seed: int,
        start_time: int | None,
        actor: str,
    ) -> dict[str, Any]:
        pkg = self.store.package(package_version)
        if pkg is None:
            raise TradingError(f"unknown package version {package_version}")
        state = self.store.eligibility_state(package_version)
        if state not in ("paper_eligible", "paper_testing"):
            raise TradingError(
                f"version is {state}; a paper account needs paper_eligible "
                "(every validation gate passed)"
            )
        prof = self.store.risk_profile(risk_profile)
        if prof is None:
            raise TradingError(
                f"unknown risk profile {risk_profile}; pin a version as profile_id@version"
            )
        gate = risk.strategy_gate(prof["limits"], pkg["body"])
        if gate:
            raise TradingError("risk profile refuses this strategy: " + "; ".join(gate))
        active = [a for a in self.store.accounts(500) if a["status"] in ACTIVE]
        if len(active) >= self.max_accounts:
            raise TradingError(
                f"{len(active)} paper accounts are active; the limit is {self.max_accounts}"
            )
        bars = self.load_feed(feed)
        body = pkg["body"]
        if bars.instrument not in body["instruments"]:
            raise TradingError(f"{bars.instrument} is not one of the package's instruments")
        if bars.timeframe not in body["timeframes"]:
            raise TradingError(f"{bars.timeframe} is not one of the package's timeframes")
        if bars.series != "historical":
            raise TradingError("paper trading needs historical or live data, not synthetic")
        caps = capabilities.of_bars(bars, declared_types(bars))
        miss = capabilities.check(body["required_capabilities"], caps["capabilities"])
        if miss:
            raise TradingError("the feed lacks required capabilities: " + "; ".join(miss))
        spec = self.spec_for(bars.instrument)
        if spec is None:
            raise TradingError(
                f"no complete symbol specification for {bars.instrument}: declare one or "
                "connect a paired MT5 terminal"
            )
        start = 200  # warm-up for the rule's indicators
        if start_time is not None:
            start = max(start, int(np.searchsorted(bars.t, start_time)))
        if feed["type"] == "dataset" and start >= len(bars):
            raise TradingError("the feed has no bars after the start")
        if feed["type"] == "dataset":
            label, h = f"{feed['dataset_id']}@{feed['version']}", bars.content_hash()
        else:
            label = mt5_dataset_id(feed["terminal_id"], feed["symbol"], feed["timeframe"]) + "@live"
            h = ""  # a live feed grows; each stored version has its own hash
        meta = {"label": label, "hash": h, "series": bars.series}
        self._govern(
            "paper.create",
            package_version_id=package_version,
            risk_profile=risk_profile,
            instrument=bars.instrument,
            feed=feed,
            actor=actor,
            new_account=True,
        )
        self.eligibility.start_paper(package_version, actor)
        acct = self.store.create_account(
            name=name,
            package_version=package_version,
            risk_profile=risk_profile,
            feed=feed | meta,
            symbol_spec=spec.to_dict(),
            seed=seed,
            state=initial_state(balance, start),
            actor=actor,
        )
        return acct

    def control(self, account_id: str, action: str, actor: str) -> dict[str, Any]:
        a = self.store.account(account_id)
        if a is None:
            raise TradingError(f"unknown paper account {account_id}")
        st = a["status"]
        if action in ("start", "resume"):
            # Stop and pause are safety actions and are never blocked.
            try:
                self._govern_account(a, f"paper.{action}", actor)
            except GovernanceBlocked as exc:
                failed = "; ".join(f"{c['name']}: {c['detail']}" for c in exc.decision.failures)
                raise TradingError(f"trading governance refused paper.{action}: {failed}") from exc
        if action == "start":
            if st not in ("created", "paused"):
                raise TradingError(f"account is {st}; only a created or paused account starts")
            out = self.store.update_account(account_id, status="running", pause_requested=False)
        elif action == "pause":
            if st != "running":
                raise TradingError(f"account is {st}; only a running account pauses")
            out = self.store.update_account(account_id, pause_requested=True)
        elif action == "resume":
            if st != "paused":
                raise TradingError(f"account is {st}; only a paused account resumes")
            out = self.store.update_account(account_id, status="running", pause_requested=False)
        elif action == "stop":
            if st in ("stopped", "completed"):
                return a
            out = self.store.update_account(account_id, stop_requested=True)
            if st != "running":
                out = self.paper.step(account_id)  # flatten now; no worker step will come
        else:
            raise TradingError("action must be start, pause, resume or stop")
        self.store.journal(f"paper.{action}", account_id, {"from": st}, actor)
        return out

    def run_batch(self, account_id: str) -> dict[str, Any]:
        """Steps until the time budget is used or the account leaves running."""
        deadline = time.monotonic() + self.batch_seconds
        a = self.store.account(account_id)
        stopping = a is not None and (a["pause_requested"] or a["stop_requested"])
        if a is not None and a["status"] == "running" and not stopping:
            try:
                self._govern_account(a, "paper.step", "worker:task:trading.paper.run")
            except GovernanceBlocked as exc:
                # Not stepped: the account is paused with the reason, so the
                # workflow ends instead of retrying a refused step.
                self.store.update_account(account_id, pause_requested=True)
                self.store.journal(
                    "governance.block", account_id, exc.decision.as_dict(), "governance"
                )
                return self.paper.step(account_id, self.batch_bars)
        while True:
            a = self.paper.step(account_id, self.batch_bars)
            if a["status"] != "running" or a["pause_requested"] or a["stop_requested"]:
                if a["pause_requested"] or a["stop_requested"]:
                    a = self.paper.step(account_id, self.batch_bars)
                return a
            caught_up = a["state"]["cursor"] >= len(self.load_feed(a["feed"]))
            if caught_up or time.monotonic() >= deadline:
                return a


    def _govern(self, operation: str, **kw: Any) -> None:
        if self.governance is None:
            raise TradingError("trading governance is not configured; refusing")
        try:
            self.governance.require(operation, **kw)
        except GovernanceBlocked as exc:
            failed = "; ".join(f"{c['name']}: {c['detail']}" for c in exc.decision.failures)
            raise TradingError(f"trading governance refused {operation}: {failed}") from exc

    def _govern_account(self, account: dict[str, Any], operation: str, actor: str) -> None:
        if self.governance is None:
            raise TradingError("trading governance is not configured; refusing")
        self.governance.for_account(account, operation, actor)


def declared_types(bars: Bars) -> list[str] | None:
    """The source's declared data types: from the dataset's metadata, or the
    Phase 11 provider it came from. Unknown sources declare nothing, so
    only the columns can grant capabilities."""
    dt = bars.meta.get("data_types")
    if isinstance(dt, list):
        return [str(x) for x in dt]
    prov = default_providers().get(bars.source)
    return list(prov.data_types) if prov is not None else None


def build_trading(settings: Settings, discovery: DiscoveryRuntime | None) -> TradingRuntime | None:
    if discovery is None or not settings.research_data_path:
        return None
    root = Path(settings.research_data_path)
    url = settings.research_url or f"sqlite:///{root / 'research.db'}"
    # Created when missing like the other research stores; PostgreSQL
    # deployments also have them from Alembic 0008_trading.
    store = TradingStore(url, create=True)
    bridge = build_bridge(settings, store, discovery.datasets)
    rt = TradingRuntime(
        store=store,
        research=discovery.store,
        datasets=discovery.datasets,
        bridge=bridge,
        eligibility=None,  # type: ignore[arg-type]
        paper=None,  # type: ignore[arg-type]
        risk=RiskRuntime(store),
        max_accounts=settings.trading_max_paper_accounts,
        batch_bars=settings.trading_batch_bars,
        batch_seconds=settings.trading_batch_seconds,
    )
    rt.eligibility = Eligibility(
        store,
        discovery.store,
        load=rt.load,
        spec_for=rt.spec_for,
        end_of=rt.end_of,
        code_version=lambda: discovery.store._code_version,
    )
    rt.paper = PaperEngine(store, rt.load_feed)
    rt.governance = TradingGovernance(
        store,
        max_accounts=settings.trading_max_paper_accounts,
        terminal_view=bridge.terminal_view,
    )
    return rt


def ensure_workflows(engine: Any) -> None:
    from ai.workflows.engine import EngineError

    spec = PAPER_WORKFLOW
    try:
        engine.get_workflow(spec["id"])
    except EngineError:
        try:
            engine.create_workflow(spec, actor="system:trading")
            return
        except EngineError as exc:
            if exc.code != "workflow_exists":
                raise
    engine.update_workflow(spec["id"], spec, actor="system:trading")
