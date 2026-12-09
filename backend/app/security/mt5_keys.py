"""MT5 bridge keys, signature v2.

Header: ``X-Thanos-Signature: v2 kid=<id>,ts=<unix seconds>,nonce=<16-64 chars>,sig=<hex>``
where ``sig = HMAC-SHA256(secret, m)`` and
``m = "v2\\n" + kid + "\\n" + ts + "\\n" + nonce + "\\n" + sha256_hex(body)``.

Each key is bound to one terminal id, expires, can be revoked, and is stored
encrypted with the SecretBox. The secret is returned once, at issue. A nonce
is accepted once per key; the timestamp must be within the window, so the
nonce table only needs to remember the window.
"""

from __future__ import annotations

import re
import secrets
import time
from collections.abc import Callable
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from app.security import crypto
from app.security.store import SecMt5Key, SecNonce, SecurityStore
from research.trading.mt5 import BridgeRefused

_HEADER = re.compile(
    r"^v2 kid=(?P<kid>[A-Za-z0-9_-]{8,32}),ts=(?P<ts>\d{9,11}),"
    r"nonce=(?P<nonce>[A-Za-z0-9_-]{16,64}),sig=(?P<sig>[0-9a-f]{64})$"
)
_TERMINAL = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")


def signing_message(kid: str, ts: str, nonce: str, body: bytes) -> bytes:
    return f"v2\n{kid}\n{ts}\n{nonce}\n{crypto.sha256_hex(body)}".encode()


def sign_v2(kid: str, secret: str, body: bytes, ts: int, nonce: str) -> str:
    """Client-side helper (tests and tooling); the EA does the same in MQL5."""
    sig = crypto.hmac_hex(secret.encode(), signing_message(kid, str(ts), nonce, body))
    return f"v2 kid={kid},ts={ts},nonce={nonce},sig={sig}"


class Mt5KeyService:
    def __init__(
        self,
        store: SecurityStore,
        box: crypto.SecretBox | None,
        *,
        window_s: float = 120,
        default_ttl_s: float = 90 * 86400,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.store = store
        self.box = box
        self.window_s = window_s
        self.default_ttl_s = default_ttl_s
        self.clock = clock
        self._last_purge = 0.0

    @property
    def configured(self) -> bool:
        return self.box is not None

    def _need_box(self) -> crypto.SecretBox:
        if self.box is None:
            raise BridgeRefused(
                "bridge_not_configured", "THANOS_SECRET_KEYS is needed to store bridge keys"
            )
        return self.box

    def issue(self, actor: str, terminal_id: str, ttl_s: float | None = None) -> dict[str, Any]:
        box = self._need_box()
        if not _TERMINAL.fullmatch(terminal_id):
            raise BridgeRefused("bad_terminal", "terminal id must be 1-64 of A-Z a-z 0-9 _ . : -")
        ttl = self.default_ttl_s if ttl_s is None else ttl_s
        if not 3600 <= ttl <= 366 * 86400:
            raise BridgeRefused("bad_ttl", "ttl must be between 1 hour and 366 days")
        kid = "k" + secrets.token_hex(8)
        secret = secrets.token_hex(32)  # 256 bits, hex so the EA can use it as typed
        now = self.clock()
        with self.store.tx() as s:
            s.add(
                SecMt5Key(
                    id=kid,
                    terminal_id=terminal_id,
                    secret_enc=box.encrypt(secret.encode(), aad=kid.encode()),
                    created_by=actor[:120],
                    created_at=now,
                    expires_at=now + ttl,
                )
            )
        return {
            "kid": kid,
            "secret": secret,
            "terminal_id": terminal_id,
            "expires_at": now + ttl,
            "note": "the secret is shown once; put it in the EA input InpSecret",
        }

    def rotate(self, actor: str, terminal_id: str, grace_s: float = 3600) -> dict[str, Any]:
        """Issue a new key and cut the terminal's other keys to a short grace period."""
        new = self.issue(actor, terminal_id)
        now = self.clock()
        with self.store.tx() as s:
            for k in s.scalars(
                select(SecMt5Key).where(
                    SecMt5Key.terminal_id == terminal_id,
                    SecMt5Key.revoked_at.is_(None),
                    SecMt5Key.id != new["kid"],
                )
            ):
                k.expires_at = min(k.expires_at, now + grace_s)
        return new

    def revoke(self, kid: str, reason: str) -> dict[str, Any]:
        with self.store.tx() as s:
            k = s.get(SecMt5Key, kid)
            if k is None:
                raise KeyError(kid)
            if k.revoked_at is None:
                k.revoked_at = self.clock()
                k.revoked_reason = reason[:200]
            return self._view(k)

    def _view(self, k: SecMt5Key) -> dict[str, Any]:
        now = self.clock()
        state = "revoked" if k.revoked_at else ("expired" if k.expires_at <= now else "active")
        return {
            "kid": k.id,
            "terminal_id": k.terminal_id,
            "created_by": k.created_by,
            "created_at": k.created_at,
            "expires_at": k.expires_at,
            "revoked_at": k.revoked_at,
            "revoked_reason": k.revoked_reason,
            "last_used_at": k.last_used_at,
            "state": state,
        }

    def list(self) -> list[dict[str, Any]]:
        with self.store.tx() as s:
            return [
                self._view(k)
                for k in s.scalars(select(SecMt5Key).order_by(SecMt5Key.created_at.desc()))
            ]

    def rewrap(self) -> int:
        box = self._need_box()
        n = 0
        with self.store.tx() as s:
            for k in s.scalars(select(SecMt5Key)):
                if box.key_id(k.secret_enc) != box.active:
                    k.secret_enc = box.rewrap(k.secret_enc, aad=k.id.encode())
                    n += 1
        return n

    # ------------------------------------------------------------ verification
    def verify(self, body: bytes, header: str, now: float | None = None) -> str:
        """Return the terminal id the key is bound to, or raise BridgeRefused."""
        box = self._need_box()
        now = self.clock() if now is None else now
        m = _HEADER.fullmatch(header.strip())
        if m is None:
            raise BridgeRefused("bad_signature", "signature header is not v2 format")
        kid, ts, nonce, sig = m["kid"], m["ts"], m["nonce"], m["sig"]
        if abs(now - int(ts)) > self.window_s:
            raise BridgeRefused("stale_timestamp", "signature timestamp is outside the window")
        with self.store.tx() as s:
            k = s.get(SecMt5Key, kid)
            if k is None:
                raise BridgeRefused("unknown_key", "no such bridge key")
            if k.revoked_at is not None:
                raise BridgeRefused("revoked_key", "the bridge key is revoked")
            if k.expires_at <= now:
                raise BridgeRefused("expired_key", "the bridge key has expired")
            secret = box.decrypt(k.secret_enc, aad=kid.encode())
            terminal = k.terminal_id
        expected = crypto.hmac_hex(secret, signing_message(kid, ts, nonce, body))
        if not crypto.equal(expected, sig):
            raise BridgeRefused("bad_signature", "signature does not match the body")
        try:
            with self.store.tx() as s:
                s.add(SecNonce(id=crypto.sha256_hex(f"{kid}|{nonce}"), kid=kid, at=now))
                k = s.get(SecMt5Key, kid)
                if k is not None:
                    k.last_used_at = now
        except IntegrityError:
            raise BridgeRefused("replay", "this nonce was already used") from None
        self._purge(now)
        return terminal

    def _purge(self, now: float) -> None:
        if now - self._last_purge < 60:
            return
        self._last_purge = now
        with self.store.tx() as s:
            s.execute(delete(SecNonce).where(SecNonce.at < now - 2 * self.window_s - 60))
