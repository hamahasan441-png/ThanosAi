"""Risk engine wiring (Phase 13 section 8).

The risk engine (``research/trading/risk.py``) is deterministic code with
no model call. Profiles are written only through the trusted API, each
change a new immutable version with a reason; a workflow task, research
agent or model has no route to them. There is no default profile: an
account must pin a profile version, and a missing limit rejects every
order (fail closed).
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from research.trading import portfolio, risk
from research.trading.contracts import SymbolSpec
from research.trading.store import TradingError, TradingStore


@dataclass
class RiskRuntime:
    store: TradingStore

    def save_profile(
        self, profile_id: str, limits: dict[str, Any], reason: str, actor: str
    ) -> dict[str, Any]:
        return self.store.save_risk_profile(profile_id, limits, reason=reason, actor=actor)

    def evaluate(
        self,
        profile_id: str,
        account_id: str,
        intent: dict[str, Any],
        market: dict[str, Any],
    ) -> dict[str, Any]:
        """Check a hypothetical order against a paper account's state.
        Nothing is submitted; the decision is recorded in the journal."""
        prof = self.store.risk_profile(profile_id)
        acct = self.store.account(account_id)
        if acct is None:
            raise TradingError(f"unknown paper account {account_id}")
        pkg = self.store.package(acct["package_version"])
        spec = SymbolSpec.from_dict(acct["symbol_spec"])
        st = acct["state"]
        now = time.time()
        margin = None
        if spec.margin_per_lot is not None:
            margin = sum(p["volume"] * spec.margin_per_lot for p in st["open"])
        ctx = risk.RiskContext(
            now=now,
            account=risk.AccountState(
                equity=st["equity"],
                balance=st["balance"],
                margin_used=margin,
                free_margin=None if margin is None else st["equity"] - margin,
                # A paper account's state is as old as its last processed bar.
                as_of=float(st["last_bar_time"]) if st.get("last_bar_time") else None,
                day_start_equity=st["day_start_equity"],
                week_start_equity=st["week_start_equity"],
                peak_equity=st["peak_equity"],
                consecutive_losses=st["consecutive_losses"],
                execution_failures=st["execution_failures"],
            ),
            positions=list(st["open"]),
            market=risk.MarketState(
                bid=market.get("bid"),
                ask=market.get("ask"),
                as_of=market.get("as_of"),
                market_open=market.get("market_open"),
                typical_spread=market.get("typical_spread"),
            ),
            spec=spec,
            kill=self.store.engaged(
                account_id=account_id, strategy_id=pkg["strategy_id"] if pkg else ""
            ),
            strategy_limits=(pkg or {}).get("body", {}).get("risk_limits", {}),
        )
        order = risk.OrderIntent(
            symbol=spec.symbol,
            direction=int(intent["direction"]),
            entry=float(intent["entry"]),
            stop=float(intent["stop"]),
            target=intent.get("target"),
            volume=float(intent["volume"]),
            strategy_version=acct["package_version"],
            account_id=account_id,
        )
        out = risk.evaluate(prof["limits"] if prof else None, order, ctx)
        out["profile"] = profile_id if prof else None
        self.store.journal(
            "risk.evaluate",
            account_id,
            {"approved": out["approved"], "failed": out["failed"], "profile": profile_id},
            "api",
        )
        return out

    def exposure(self, account_id: str) -> dict[str, Any]:
        acct = self.store.account(account_id)
        if acct is None:
            raise TradingError(f"unknown paper account {account_id}")
        st = acct["state"]
        out = portfolio.exposure(st["open"], st["equity"], {})
        out["account_id"] = account_id
        out["mode"] = "paper"
        return out
