"""Trading Governance Policy Engine (Phase 14).

An independent check that runs immediately before a paper account is created,
started, resumed or stepped. It does not trust what the account creation
checked earlier; it recomputes from stored records:

* live trading: always refused. This build has no order path; the request
  mode must be ``paper``. The settings validator refuses
  ``THANOS_LIVE_TRADING_ENABLED=true`` before the process starts.
* package integrity: the stored body must still hash to its version id;
* eligibility: the latest state allows paper, the history follows the ladder
  in order, and every validation state carries evidence;
* provenance: the package names the research version it came from;
* risk: the pinned profile exists, its stored hash matches its limits, and it
  accepts the strategy;
* restrictions and exposure: the instrument is in the package; active paper
  accounts are within the limit;
* kill switches: global, strategy and account;
* data freshness and terminal identity for MT5 feeds: the terminal is paired,
  trusted by the key service, connected and its clock is not suspect;
* authorization context: an authenticated actor that is not a model;
* journal integrity: the hash-chained trading journal verifies.

Database manipulation of packages, profiles or the journal is detected here
because each check re-derives a hash. A database owner who rewrites a record
and its hash consistently is outside this guarantee; see
docs/PHASE14_THREAT_MODEL.md.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from research.trading.contracts import package_version
from research.trading.risk import strategy_gate
from research.trading.store import TradingStore, sha
from research.trading.validation import LADDER

# States in which a paper account may be created or keep running.
ALLOWED_STATES = ("paper_eligible", "paper_testing", "paper_validated", "human_review_required")
# Gate states whose ladder entry must carry evidence.
EVIDENCE_STATES = set(LADDER[1:8])
MODEL_ACTORS = ("agent:", "model:", "provider:")


@dataclass
class Decision:
    allowed: bool
    operation: str
    subject: str
    checks: list[dict[str, Any]] = field(default_factory=list)
    live_trading: str = "hard_disabled"
    checked_at: float = 0.0

    @property
    def failures(self) -> list[dict[str, Any]]:
        return [c for c in self.checks if not c["ok"]]

    def as_dict(self) -> dict[str, Any]:
        return {
            "allowed": self.allowed,
            "operation": self.operation,
            "subject": self.subject,
            "mode": "paper",
            "live_trading": self.live_trading,
            "order_path": "none",
            "checks": self.checks,
            "failures": [c["name"] for c in self.failures],
            "checked_at": self.checked_at,
        }


class GovernanceBlocked(Exception):
    def __init__(self, decision: Decision) -> None:
        names = ", ".join(c["name"] for c in decision.failures)
        super().__init__(f"trading governance blocked {decision.operation}: {names}")
        self.decision = decision


class TradingGovernance:
    def __init__(
        self,
        store: TradingStore,
        *,
        max_accounts: int,
        terminal_view: Callable[[str], dict[str, Any]] | None = None,
        terminal_trusted: Callable[[str], bool] | None = None,
        on_decision: Callable[[Decision, str], None] | None = None,
        journal_ttl_s: float = 30.0,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.store = store
        self.max_accounts = max_accounts
        self.terminal_view = terminal_view
        self.terminal_trusted = terminal_trusted
        self.on_decision = on_decision
        self.journal_ttl_s = journal_ttl_s
        self.clock = clock
        self._journal: tuple[float, dict[str, Any]] | None = None

    # ------------------------------------------------------------ entry
    def evaluate(
        self,
        operation: str,
        *,
        package_version_id: str,
        risk_profile: str,
        instrument: str | None,
        feed: dict[str, Any] | None,
        actor: str,
        account_id: str | None = None,
        mode: str = "paper",
        new_account: bool = False,
    ) -> Decision:
        d = Decision(True, operation, account_id or package_version_id, checked_at=self.clock())

        def check(name: str, ok: bool, detail: str = "") -> None:
            d.checks.append({"name": name, "ok": bool(ok), "detail": detail})

        check(
            "live_trading_disabled",
            mode == "paper",
            "only paper is possible; this build has no order path"
            if mode == "paper"
            else f"mode {mode!r} refused: live trading is hard-disabled",
        )
        pkg = self.store.package(package_version_id)
        if pkg is None:
            check("package_integrity", False, "package not found")
        else:
            ok = package_version(pkg["body"]) == pkg["version"]
            check(
                "package_integrity",
                ok,
                "body hashes to its version" if ok else "stored body was altered",
            )
            self._eligibility(pkg, check)
            check(
                "provenance",
                bool(pkg.get("research_version_id")),
                f"research version {pkg.get('research_version_id') or 'missing'}",
            )
            self._risk(pkg, risk_profile, check)
            body = pkg["body"]
            if instrument is not None:
                check(
                    "symbol_restriction",
                    instrument in body.get("instruments", []),
                    f"{instrument} in package: {instrument in body.get('instruments', [])}",
                )
            kill = self.store.engaged(account_id=account_id or "-", strategy_id=pkg["strategy_id"])
            engaged = [k for k, v in kill.items() if v]
            check(
                "kill_switch",
                not engaged,
                "engaged: " + ", ".join(engaged) if engaged else "released",
            )
        if new_account:
            active = [
                a
                for a in self.store.accounts(500)
                if a["status"] in ("created", "running", "paused")
            ]
            check(
                "exposure",
                len(active) < self.max_accounts,
                f"{len(active)} active paper accounts; limit {self.max_accounts}",
            )
        self._feed(feed or {}, check)
        check(
            "authorization_context",
            bool(actor) and not actor.startswith(MODEL_ACTORS) and actor != "anonymous",
            f"actor {actor or 'missing'}",
        )
        j = self._journal_state()
        check(
            "journal_integrity",
            bool(j.get("intact")),
            f"{j.get('entries')} entries" if j.get("intact") else f"broken at {j.get('broken_at')}",
        )
        d.allowed = not d.failures
        if self.on_decision is not None:
            self.on_decision(d, actor)
        return d

    def require(self, operation: str, **kw: Any) -> Decision:
        d = self.evaluate(operation, **kw)
        if not d.allowed:
            raise GovernanceBlocked(d)
        return d

    def for_account(self, account: dict[str, Any], operation: str, actor: str) -> Decision:
        return self.require(
            operation,
            package_version_id=account["package_version"],
            risk_profile=account["risk_profile"],
            instrument=(account.get("symbol_spec") or {}).get("symbol"),
            feed=account.get("feed"),
            actor=actor,
            account_id=account["account_id"],
        )

    # ------------------------------------------------------------ parts
    def _eligibility(self, pkg: dict[str, Any], check: Callable[..., None]) -> None:
        hist = pkg.get("eligibility") or self.store.eligibility(pkg["version"])
        states = [h["state"] for h in hist]
        latest = states[-1] if states else "unknown"
        check("eligibility", latest in ALLOWED_STATES, f"latest state {latest}")
        # A paper state is legitimate only after a paper_eligible entry: a row
        # inserted straight into the table without the gates is caught here.
        first = next((i for i, st in enumerate(states) if st in LADDER[7:]), None)
        ok = first is not None and states[first] == "paper_eligible"
        check(
            "eligibility_ladder",
            ok,
            "paper_eligible precedes paper states"
            if ok
            else "no paper_eligible entry before paper use",
        )
        missing = [
            h["state"]
            for h in hist
            if (h["state"] in EVIDENCE_STATES or h["state"] == "paper_eligible")
            and not h.get("evidence")
        ]
        check(
            "evidence",
            not missing,
            "every gate has evidence" if not missing else "no evidence for " + ", ".join(missing),
        )

    def _risk(self, pkg: dict[str, Any], pinned: str, check: Callable[..., None]) -> None:
        prof = self.store.risk_profile(pinned)
        if prof is None:
            check("risk_profile", False, f"unknown profile {pinned}")
            return
        intact = sha(prof["limits"]) == prof.get("body_hash", "")
        check(
            "risk_profile_integrity",
            intact,
            "limits match their stored hash" if intact else "limits were altered",
        )
        gate = strategy_gate(prof["limits"], pkg["body"])
        check("risk_profile", not gate, "; ".join(gate) or f"{pinned} accepts the strategy")

    def _feed(self, feed: dict[str, Any], check: Callable[..., None]) -> None:
        if feed.get("type") != "mt5":
            check("data_freshness", True, "historical dataset replay; freshness not applicable")
            return
        tid = str(feed.get("terminal_id", ""))
        if self.terminal_trusted is not None:
            trusted = self.terminal_trusted(tid)
            check(
                "terminal_identity",
                trusted,
                "terminal has an active bridge key" if trusted else "no active bridge key",
            )
        if self.terminal_view is None:
            check("data_freshness", False, "terminal state unavailable")
            return
        try:
            v = self.terminal_view(tid)
        except Exception as exc:  # unknown terminal
            check("terminal_identity", False, str(exc)[:200])
            return
        check(
            "terminal_paired", bool(v.get("paired")), "paired" if v.get("paired") else "not paired"
        )
        fresh = v.get("connection") == "connected" and not v.get("clock_suspect")
        check(
            "data_freshness",
            fresh,
            f"connection {v.get('connection')}, clock suspect: {bool(v.get('clock_suspect'))}",
        )

    def _journal_state(self) -> dict[str, Any]:
        now = self.clock()
        if self._journal is None or now - self._journal[0] > self.journal_ttl_s:
            self._journal = (now, self.store.verify_journal())
        return self._journal[1]

    def status(self) -> dict[str, Any]:
        j = self._journal_state()
        return {
            "live_trading": "hard_disabled",
            "order_path": "none",
            "mode": "paper_only",
            "journal": j,
            "kill_switches": self.store.kill_state(),
            "checks": [
                "live_trading_disabled",
                "package_integrity",
                "eligibility",
                "eligibility_ladder",
                "evidence",
                "provenance",
                "risk_profile_integrity",
                "risk_profile",
                "symbol_restriction",
                "kill_switch",
                "exposure",
                "terminal_identity",
                "terminal_paired",
                "data_freshness",
                "authorization_context",
                "journal_integrity",
            ],
        }
