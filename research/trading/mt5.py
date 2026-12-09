"""MT5 bridge, protocol ``thanos.mt5/1`` (Phase 13 section 4).

Read-only telemetry from a MetaTrader 5 terminal. The MQL5 Expert Advisor
(``research/trading/mql5/ThanosBridge.mq5``) posts JSON envelopes to the
local backend over HTTP; each body is signed with HMAC-SHA256 using the
shared secret ``THANOS_MT5_BRIDGE_SECRET``. The backend answers with the
server time (clock check) and any pending read-only requests.

Nothing here sends an order. The protocol has no order message, the
request types are read-only, and the EA contains no trade call.

Rules enforced on every message:

* signature, size, JSON, envelope schema and protocol version;
* a terminal must say ``hello`` and be paired by an operator before its
  data is used;
* the session must match the latest ``hello``;
* a message id seen before is a duplicate and is not applied again;
* a sequence number at or below the last applied one is out of order and
  is not applied; a jump is applied and counted as a gap;
* clock offset beyond ``max_skew_ms`` marks the terminal's data suspect;
* every stored field carries its source time and a quality of ``fresh``,
  ``stale`` or ``unavailable``; a missing field is ``unavailable`` (``None``),
  never zero.
"""

from __future__ import annotations

import copy
import hashlib
import hmac
import json
import math
import re
import time
from typing import Any

from research.trading.store import TradingStore, sha

PROTOCOL = "thanos.mt5/1"
MAX_BODY = 1_000_000
KINDS = (
    "hello",
    "heartbeat",
    "account",
    "symbols",
    "positions",
    "orders",
    "quotes",
    "bars",
    "ticks",
    "depth",
    "error",
)
# Requests the backend may ask the EA for. There is no order request.
REQUEST_TYPES = ("bars", "ticks", "symbol", "depth")
_ID = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
_SYM = re.compile(r"^[A-Za-z0-9._#-]{1,32}$")

ACCOUNT_FIELDS = (
    "login_hash",
    "server",
    "company",
    "currency",
    "leverage",
    "balance",
    "equity",
    "margin",
    "free_margin",
    "margin_level",
    "trade_mode",
    "trade_allowed",
)
SYMBOL_FIELDS = (
    "digits",
    "point",
    "tick_size",
    "tick_value",
    "contract_size",
    "volume_min",
    "volume_max",
    "volume_step",
    "stops_level",
    "freeze_level",
    "margin_initial",
    "currency_base",
    "currency_profit",
    "currency_margin",
    "trade_mode",
    "spread",
    "spread_float",
)
TERMINAL_FIELDS = ("build", "name", "company", "connected", "trade_allowed", "path_hash")
MAX_TICKS = 2000
MAX_BARS = 5000


class BridgeRefused(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def sign(secret: str, body: bytes) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def _basis(p: dict[str, Any]) -> dict[str, Any]:
    """How the EA converted broker server time. MT5 stamps bars and ticks
    in the broker's server zone; the EA subtracts the current offset. Bars
    from before a daylight-saving change can then be an hour off."""
    off = p.get("server_utc_offset_s")
    ok = p.get("time_basis") == "utc" and isinstance(off, int) and abs(off) <= 14 * 3600
    return {
        "time_basis": "utc_from_current_server_offset" if ok else "unknown",
        "server_utc_offset_s": off if ok else None,
    }


def _f(v: Any) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return float(v) if math.isfinite(v) else None


class Bridge:
    def __init__(
        self,
        store: TradingStore,
        secret: str | None,
        *,
        stale_s: float = 10.0,
        heartbeat_timeout_s: float = 15.0,
        max_skew_ms: float = 5_000,
        on_bars: Any = None,
        verifier: Any = None,
        legacy_v1: bool = True,
    ) -> None:
        self.store = store
        self._secret = secret
        # Signature v2 (Phase 14): ``verifier(body, header, now)`` checks a
        # per-terminal key, timestamp and nonce and returns the terminal id
        # the key is bound to, or raises BridgeRefused. v1 (one shared
        # secret over the body) is accepted only while ``legacy_v1`` is on.
        self.verifier = verifier
        self.legacy_v1 = legacy_v1
        self.stale_s = stale_s
        self.heartbeat_timeout_s = heartbeat_timeout_s
        self.max_skew_ms = max_skew_ms
        # Callback (terminal_id, symbol, timeframe, rows, meta) to keep
        # history bars as a dataset; None keeps only the last bars in state.
        self.on_bars = on_bars

    @property
    def configured(self) -> bool:
        return self.verifier is not None or bool(self._secret and self.legacy_v1)

    # ------------------------------------------------------------ ingest
    def ingest(self, body: bytes, signature: str | None, now: float | None = None) -> dict:
        now = time.time() if now is None else now
        if not self.configured:
            raise BridgeRefused("bridge_not_configured", "no bridge key or secret is configured")
        if len(body) > MAX_BODY:
            raise BridgeRefused("too_large", f"body over {MAX_BODY} bytes")
        bound: str | None = None
        if signature and signature.startswith("v2 "):
            if self.verifier is None:
                raise BridgeRefused("bridge_not_configured", "signature v2 keys are not configured")
            bound = self.verifier(body, signature, now)
        elif not (self._secret and self.legacy_v1):
            raise BridgeRefused("bad_signature", "signature v1 is disabled; use a v2 bridge key")
        elif not signature or not hmac.compare_digest(sign(self._secret, body), signature.lower()):
            raise BridgeRefused("bad_signature", "signature does not match the body")
        try:
            msg = json.loads(body)
        except (ValueError, UnicodeDecodeError) as exc:
            raise BridgeRefused("malformed", "body is not JSON") from exc
        env = self._envelope(msg)
        if bound is not None and env["terminal_id"] != bound:
            raise BridgeRefused("terminal_mismatch", "the key is bound to a different terminal")
        tid, sid, mid = env["terminal_id"], env["session_id"], env["message_id"]
        phash = sha(msg.get("payload"))
        src = env["sent_at_ms"] / 1000.0

        def record(status: str, reason: str = "") -> bool:
            return self.store.record_message(
                terminal_id=tid,
                session_id=sid,
                message_id=mid,
                seq=env["seq"],
                kind=env["kind"],
                status=status,
                reason=reason,
                source_time=src,
                payload_hash=phash,
            )

        term = self.store.terminal(tid)
        if env["kind"] == "hello":
            if not record("accepted", "hello"):
                return self._reply(tid, "duplicate", now)
            p = env["payload"]
            state = (term or {}).get("state", {}) | {
                "terminal": {k: {"value": p.get(k), "source_time": src} for k in TERMINAL_FIELDS},
                "hello_at": now,
            }
            self.store.upsert_terminal(
                tid,
                protocol=PROTOCOL,
                session_id=sid,
                last_seq=env["seq"],
                last_message_at=now,
                clock_offset_ms=now * 1000 - env["sent_at_ms"],
                state=state,
            )
            if term is None:
                self.store.journal("mt5.hello", tid, {"session": sid}, "bridge")
            return self._reply(tid, "accepted", now)
        if term is None:
            record("rejected", "unknown terminal: send hello first")
            raise BridgeRefused("unknown_terminal", "send hello first")
        if not term["paired"]:
            record("rejected", "terminal not paired")
            raise BridgeRefused("not_paired", "an operator must pair this terminal")
        if sid != term["session_id"]:
            record("rejected", "session does not match the last hello")
            raise BridgeRefused("unknown_session", "session changed; send hello")
        st = term["state"]
        if self.store.has_message(mid):
            st["duplicates"] = st.get("duplicates", 0) + 1
            self.store.upsert_terminal(tid, state=st)
            return self._reply(tid, "duplicate", now)
        if env["seq"] <= term["last_seq"]:
            if record("out_of_order", f"seq {env['seq']} <= last applied {term['last_seq']}"):
                st["out_of_order"] = st.get("out_of_order", 0) + 1
                self.store.upsert_terminal(tid, state=st)
            return self._reply(tid, "out_of_order", now)
        new = copy.deepcopy(st)
        if env["seq"] > term["last_seq"] + 1:
            new["gaps"] = new.get("gaps", 0) + (env["seq"] - term["last_seq"] - 1)
        offset = now * 1000 - env["sent_at_ms"]
        new["clock_suspect"] = abs(offset) > self.max_skew_ms
        try:
            self._apply(new, env, src, tid)
        except BridgeRefused as exc:
            # A malformed message is recorded and counted; its sequence number
            # is consumed so a resend must use a new one.
            if record("rejected", str(exc)):
                st["rejected"] = st.get("rejected", 0) + 1
                self.store.upsert_terminal(tid, state=st, last_seq=env["seq"], last_message_at=now)
            raise
        if not record("accepted"):
            return self._reply(tid, "duplicate", now)
        st = new
        if env.get("correlation_id"):
            st["requests"] = [
                r for r in st.get("requests", []) if r["request_id"] != env["correlation_id"]
            ]
        self.store.upsert_terminal(
            tid, state=st, last_seq=env["seq"], last_message_at=now, clock_offset_ms=offset
        )
        return self._reply(tid, "accepted", now)

    def _envelope(self, msg: Any) -> dict[str, Any]:
        if not isinstance(msg, dict):
            raise BridgeRefused("malformed", "envelope must be an object")
        if msg.get("protocol") != PROTOCOL:
            raise BridgeRefused("protocol_mismatch", f"expected {PROTOCOL}")
        for k in ("terminal_id", "session_id", "message_id"):
            if not isinstance(msg.get(k), str) or not _ID.match(msg[k]):
                raise BridgeRefused("malformed", f"{k} is missing or invalid")
        if msg.get("kind") not in KINDS:
            raise BridgeRefused("malformed", f"kind must be one of {KINDS}")
        seq = msg.get("seq")
        if not isinstance(seq, int) or isinstance(seq, bool) or not 1 <= seq < 2**53:
            raise BridgeRefused("malformed", "seq must be a positive integer")
        sent = msg.get("sent_at_ms")
        if _f(sent) is None or sent <= 0:
            raise BridgeRefused("malformed", "sent_at_ms is required")
        if not isinstance(msg.get("payload"), dict):
            raise BridgeRefused("malformed", "payload must be an object")
        cid = msg.get("correlation_id")
        if cid is not None and (not isinstance(cid, str) or not _ID.match(cid)):
            raise BridgeRefused("malformed", "correlation_id is invalid")
        return msg

    def _wrap(self, value: Any, src: float) -> dict[str, Any]:
        return {"value": value, "source_time": src}

    def _apply(self, st: dict[str, Any], env: dict[str, Any], src: float, tid: str) -> None:
        kind, p = env["kind"], env["payload"]
        basis = _basis(p)
        if kind == "heartbeat":
            st["heartbeat_at"] = src
            return
        if kind == "account":
            acct = {}
            for k in ACCOUNT_FIELDS:
                v = p.get(k)
                if k in ("currency", "server", "company", "trade_mode", "login_hash"):
                    v = v if isinstance(v, str) and len(v) <= 64 else None
                elif k == "trade_allowed":
                    v = v if isinstance(v, bool) else None
                else:
                    v = _f(v)
                acct[k] = self._wrap(v, src)
            st["account"] = acct
            return
        if kind == "symbols":
            items = p.get("items")
            if not isinstance(items, list) or len(items) > 500:
                raise BridgeRefused("malformed", "symbols.items must be a list of at most 500")
            syms = st.setdefault("symbols", {})
            for it in items:
                name = it.get("symbol") if isinstance(it, dict) else None
                if not isinstance(name, str) or not _SYM.match(name):
                    raise BridgeRefused("malformed", "symbol name invalid")
                rec = {}
                for k in SYMBOL_FIELDS:
                    v = it.get(k)
                    if k.startswith("currency_") or k == "trade_mode":
                        v = v if isinstance(v, str) and len(v) <= 16 else None
                    elif k == "spread_float":
                        v = v if isinstance(v, bool) else None
                    else:
                        v = _f(v)
                    rec[k] = self._wrap(v, src)
                syms[name] = rec
            return
        if kind == "quotes":
            items = p.get("items")
            if not isinstance(items, list) or len(items) > 500:
                raise BridgeRefused("malformed", "quotes.items must be a list")
            q = st.setdefault("quotes", {})
            for it in items:
                name, bid, ask = it.get("symbol"), _f(it.get("bid")), _f(it.get("ask"))
                t = _f(it.get("time_ms"))
                if not isinstance(name, str) or not _SYM.match(name) or t is None:
                    raise BridgeRefused("malformed", "quote needs symbol and time_ms")
                if bid is not None and ask is not None and ask < bid:
                    raise BridgeRefused("malformed", f"{name}: ask below bid")
                prev = q.get(name)
                if prev and prev["time_ms"] > t:
                    continue  # older than what we hold: do not overwrite
                q[name] = {"bid": bid, "ask": ask, "time_ms": t, "received_src": src} | basis
            return
        if kind in ("positions", "orders"):
            items = p.get("items")
            if not isinstance(items, list) or len(items) > 1000:
                raise BridgeRefused("malformed", f"{kind}.items must be a list")
            clean = []
            for it in items:
                if not isinstance(it, dict):
                    raise BridgeRefused("malformed", f"{kind} item must be an object")
                clean.append(
                    {
                        "ticket": str(it.get("ticket", ""))[:32] or None,
                        "symbol": it.get("symbol") if isinstance(it.get("symbol"), str) else None,
                        "type": str(it.get("type", ""))[:16] or None,
                        "volume": _f(it.get("volume")),
                        "price_open": _f(it.get("price_open")),
                        "sl": _f(it.get("sl")),
                        "tp": _f(it.get("tp")),
                        "profit": _f(it.get("profit")),
                        "time_ms": _f(it.get("time_ms")),
                    }
                )
            st[kind] = {"items": clean, "source_time": src, "read_only": True}
            return
        if kind == "ticks":
            name = p.get("symbol")
            items = p.get("items")
            if not isinstance(name, str) or not _SYM.match(name) or not isinstance(items, list):
                raise BridgeRefused("malformed", "ticks need symbol and items")
            ring = st.setdefault("ticks", {}).setdefault(name, [])
            seen = {r[0] for r in ring}
            for it in items[:MAX_TICKS]:
                t, bid, ask = _f(it.get("time_ms")), _f(it.get("bid")), _f(it.get("ask"))
                if t is None or t in seen:
                    continue
                vol = _f(it.get("volume"))
                ring.append([t, bid, ask, vol])
                seen.add(t)
            ring.sort(key=lambda r: r[0])
            del ring[:-MAX_TICKS]
            st.setdefault("ticks_basis", {})[name] = basis
            return
        if kind == "bars":
            name, tf, items = p.get("symbol"), p.get("timeframe"), p.get("items")
            if (
                not isinstance(name, str)
                or not _SYM.match(name)
                or tf not in ("M1", "M5", "M15", "M30", "H1", "H4", "D1")
                or not isinstance(items, list)
                or len(items) > MAX_BARS
            ):
                raise BridgeRefused("malformed", "bars need symbol, timeframe and items")
            rows = []
            for it in items:
                vals = [_f(it.get(k)) for k in ("time", "open", "high", "low", "close")]
                if any(v is None for v in vals):
                    raise BridgeRefused("malformed", "bar with a missing price or time")
                t, o, h, lo, c = vals
                if not (lo <= min(o, c) and h >= max(o, c)):
                    raise BridgeRefused("malformed", "bar high/low inconsistent")
                rows.append(
                    {
                        "time": int(t),
                        "open": o,
                        "high": h,
                        "low": lo,
                        "close": c,
                        "tick_volume": _f(it.get("tick_volume")),
                        "real_volume": _f(it.get("real_volume")),
                        "spread_points": _f(it.get("spread")),
                    }
                )
            rows.sort(key=lambda r: r["time"])
            times = [r["time"] for r in rows]
            if len(set(times)) != len(times):
                raise BridgeRefused("malformed", "duplicate bar times")
            key = f"{name}:{tf}"
            st.setdefault("bars", {})[key] = {
                "count": len(rows),
                "first": times[0] if times else None,
                "last": times[-1] if times else None,
                "source_time": src,
                "volume_semantics": "tick_volume is the count of price changes, not traded volume",
                **basis,
            }
            if self.on_bars is not None and rows:
                saved = self.on_bars(tid, name, tf, rows, {"source_time": src, **basis})
                st["bars"][key]["dataset"] = saved
            return
        if kind == "depth":
            name, levels = p.get("symbol"), p.get("levels")
            if not isinstance(name, str) or not isinstance(levels, list) or len(levels) > 200:
                raise BridgeRefused("malformed", "depth needs symbol and levels")
            clean = []
            for lv in levels:
                price, vol, side = _f(lv.get("price")), _f(lv.get("volume")), lv.get("side")
                if price is None or vol is None or side not in ("bid", "ask"):
                    raise BridgeRefused("malformed", "depth level needs price, volume, side")
                clean.append({"price": price, "volume": vol, "side": side})
            st.setdefault("depth", {})[name] = {
                "levels": clean,
                "source_time": src,
                "semantics": "this broker's displayed book, not the whole market",
            }
            return
        if kind == "error":
            errs = st.setdefault("errors", [])
            errs.append(
                {
                    "code": str(p.get("code", ""))[:32],
                    "message": str(p.get("message", ""))[:300],
                    "at": src,
                }
            )
            del errs[:-50]

    def _reply(self, tid: str, status: str, now: float) -> dict[str, Any]:
        term = self.store.terminal(tid) or {}
        return {
            "status": status,
            "protocol": PROTOCOL,
            "server_time_ms": int(now * 1000),
            "paired": bool(term.get("paired")),
            "requests": (term.get("state") or {}).get("requests", []) if term.get("paired") else [],
        }

    # ---------------------------------------------------------- control
    def pair(self, terminal_id: str, actor: str) -> dict[str, Any]:
        term = self.store.terminal(terminal_id)
        if term is None:
            raise BridgeRefused("unknown_terminal", "the terminal has not said hello")
        out = self.store.upsert_terminal(terminal_id, paired=True, paired_by=actor[:80])
        self.store.journal("mt5.paired", terminal_id, {}, actor)
        return out

    def unpair(self, terminal_id: str, actor: str) -> dict[str, Any]:
        if self.store.terminal(terminal_id) is None:
            raise BridgeRefused("unknown_terminal", "no such terminal")
        out = self.store.upsert_terminal(terminal_id, paired=False, session_id=None)
        self.store.journal("mt5.unpaired", terminal_id, {}, actor)
        return out

    def request(self, terminal_id: str, rtype: str, params: dict[str, Any]) -> dict[str, Any]:
        """Queue a read-only data request for the EA (idempotent per params)."""
        if rtype not in REQUEST_TYPES:
            raise BridgeRefused("request_refused", f"only {REQUEST_TYPES} can be requested")
        term = self.store.terminal(terminal_id)
        if term is None or not term["paired"]:
            raise BridgeRefused("not_paired", "pair the terminal first")
        sym = params.get("symbol")
        if not isinstance(sym, str) or not _SYM.match(sym):
            raise BridgeRefused("malformed", "symbol is invalid")
        req = {"type": rtype, "symbol": sym}
        if rtype in ("bars", "ticks"):
            count = params.get("count", 1000)
            if not isinstance(count, int) or not 1 <= count <= MAX_BARS:
                raise BridgeRefused("malformed", f"count must be 1..{MAX_BARS}")
            req["count"] = count
        if rtype == "bars":
            if params.get("timeframe") not in ("M1", "M5", "M15", "M30", "H1", "H4", "D1"):
                raise BridgeRefused("malformed", "timeframe is invalid")
            req["timeframe"] = params["timeframe"]
        req["request_id"] = "r" + sha(req)[:24]
        st = term["state"]
        reqs = st.setdefault("requests", [])
        if not any(r["request_id"] == req["request_id"] for r in reqs):
            reqs.append(req)
            del reqs[:-20]
            self.store.upsert_terminal(terminal_id, state=st)
        return req

    # ------------------------------------------------------------- reads
    def quality(self, src: float | None, now: float, value: Any = True) -> str:
        if value is None or src is None:
            return "unavailable"
        return "fresh" if now - src <= self.stale_s else "stale"

    def status(self, now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        if not self.configured:
            return {
                "status": "not_configured",
                "reason": "no v2 bridge key store and no legacy secret; no terminal can connect",
                "terminals": [],
                "order_path": "none",
            }
        terms = [self.terminal_view(t["terminal_id"], now) for t in self.store.terminals()]
        if not terms:
            overall = "never_connected"
        elif any(t["connection"] == "connected" for t in terms):
            overall = "connected"
        elif any(t["connection"] == "awaiting_pairing" for t in terms):
            overall = "awaiting_pairing"
        else:
            overall = "disconnected"
        return {
            "status": overall,
            "protocol": PROTOCOL,
            "terminals": terms,
            "order_path": "none",
            "note": "read-only telemetry; this build has no order path to MT5",
        }

    def terminal_view(self, terminal_id: str, now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self.store.terminal(terminal_id)
        if t is None:
            raise BridgeRefused("unknown_terminal", "no such terminal")
        last = t["last_message_at"]
        age = None if last is None else now - last
        if not t["paired"]:
            conn = "awaiting_pairing"
        elif age is None or age > 10 * self.heartbeat_timeout_s:
            conn = "disconnected"
        elif age > self.heartbeat_timeout_s:
            conn = "stale"
        else:
            conn = "connected"
        st = t["state"]

        def fields(d: dict[str, Any]) -> dict[str, Any]:
            return {
                k: {
                    "value": v["value"],
                    "source_time": v["source_time"],
                    "quality": self.quality(v["source_time"], now, v["value"]),
                }
                for k, v in d.items()
            }

        quotes = {
            k: q
            | {
                "quality": self.quality(
                    q["time_ms"] / 1000 if q.get("time_ms") else None, now, q.get("bid")
                ),
                "spread": None if q["bid"] is None or q["ask"] is None else q["ask"] - q["bid"],
            }
            for k, q in st.get("quotes", {}).items()
        }
        return {
            "terminal_id": terminal_id,
            "paired": t["paired"],
            "connection": conn,
            "last_message_age_s": None if age is None else round(age, 3),
            "last_sync": last,
            "clock_offset_ms": t["clock_offset_ms"],
            "clock_suspect": bool(st.get("clock_suspect")),
            "terminal": fields(st.get("terminal", {})),
            "account": fields(st.get("account", {})) if st.get("account") else None,
            "symbols": {k: fields(v) for k, v in st.get("symbols", {}).items()},
            "quotes": quotes,
            "positions": st.get("positions"),
            "orders": st.get("orders"),
            "bars": st.get("bars", {}),
            "ticks": {
                k: {"count": len(v), "last_ms": v[-1][0] if v else None}
                for k, v in st.get("ticks", {}).items()
            },
            "depth": st.get("depth", {}),
            "counters": {
                k: st.get(k, 0) for k in ("gaps", "duplicates", "out_of_order", "rejected")
            },
            "errors": st.get("errors", [])[-10:],
            "pending_requests": st.get("requests", []),
        }

    def ticks(self, terminal_id: str, symbol: str) -> list[list[float | None]]:
        t = self.store.terminal(terminal_id)
        return [] if t is None else t["state"].get("ticks", {}).get(symbol, [])
