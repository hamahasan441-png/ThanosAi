"""Request enforcement at the execution boundary.

Two parts:

* ``enforce`` is a dependency on every API route. It runs after routing, so it
  looks up the policy of the route that will actually execute, then
  authenticates, authorizes, rate-limits and checks idempotency immediately
  before the handler.
* ``SecurityMiddleware`` is the ASGI layer around everything: request size
  limit, cookie stripping (THANOS authenticates with bearer tokens only, so
  there is no ambient credential and no CSRF surface), CORS allowlist,
  security headers, correlation ids, the audit record of each audited request
  with its outcome, and storage of idempotent responses.
"""

from __future__ import annotations

import json
import logging
import re
import time
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy.exc import IntegrityError

from app.core.errors import AppError
from app.security.crypto import sha256_hex
from app.security.rbac import ANONYMOUS, PERMISSIONS, Denied, Principal, authorize
from app.security.redaction import contains_secret
from app.security.route_policy import R, lookup
from app.security.store import SecIdempotency

log = logging.getLogger("thanos.security")
_SAFE_ID = re.compile(r"^[A-Za-z0-9._:-]{8,128}$")
_CORR = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
INSECURE_DEV = Principal(
    "insecure-dev",
    "insecure_dev",
    "owner",
    frozenset(PERMISSIONS),
    name="auth disabled (development/test only)",
)
BRIDGE = Principal("bridge", "bridge", None, frozenset(), name="MT5 bridge (HMAC)")
MAX_STORED_RESPONSE = 256 * 1024


# Responses that show a secret once. Their idempotency record keeps the status
# but never the body, so a replay cannot show the secret a second time and the
# secret is never at rest in sec_idempotency.
ONE_TIME_SECRET_ROUTES = frozenset(
    {
        ("POST", "/identity/service-tokens"),
        ("POST", "/security/mt5/keys"),
        ("POST", "/identity/mfa/enroll"),
        ("POST", "/identity/mfa/confirm"),
        ("POST", "/identity/login"),
    }
)
WITHHELD = "__thanos_withheld__"


class IdempotentReplay(Exception):
    def __init__(self, status: int, body: str) -> None:
        super().__init__("replay")
        self.status = status
        self.body = body


async def replay_handler(request: Request, exc: IdempotentReplay) -> Response:
    return Response(
        content=exc.body,
        status_code=exc.status,
        media_type="application/json",
        headers={"Idempotent-Replayed": "true"},
    )


def _client(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _limit(rt: Any, rate: str) -> int:
    s = rt.settings
    return {
        "default": s.rate_limit_per_minute,
        "heavy": max(10, s.rate_limit_per_minute // 4),
        "auth": s.rate_limit_auth_per_minute,
        "bridge": 6000,
    }[rate]


def _deny(
    request: Request,
    rt: Any,
    principal: Principal,
    pol: R | None,
    code: str,
    message: str,
    status: int,
    event: str | None,
) -> AppError:
    rid = str(getattr(request.state, "request_id", ""))
    route = request.scope.get("route")
    request.state.denied = True  # already audited; the ASGI layer skips it
    rt.audit(
        actor=principal.id,
        actor_type=principal.kind,
        action=f"{request.method} {getattr(route, 'path', request.url.path)}",
        resource=request.url.path[:300],
        decision="deny",
        reason=code,
        request_id=rid,
        correlation_id=str(getattr(request.state, "correlation_id", rid)),
        detail={"client": _client(request), "permission": pol.permission if pol else None},
    )
    if event:
        rt.record(
            event,
            subject=principal.id if principal.authenticated else _client(request),
            actor=principal.id,
            request_id=rid,
            detail={"path": request.url.path[:200], "code": code},
        )
    return AppError(code, message, status)


async def enforce(request: Request) -> None:
    rt = request.app.state.security
    route = request.scope.get("route")
    path = getattr(route, "path", request.url.path)
    pol = lookup(request.method, path)
    request.state.policy = pol
    if pol is None:
        # Default deny: a route without a policy never runs.
        raise _deny(
            request, rt, ANONYMOUS, None, "no_route_policy", "route has no policy", 403, None
        )
    if pol.auth == "public":
        request.state.principal = ANONYMOUS
        _rate(request, rt, pol, f"ip:{_client(request)}")
        return
    if pol.auth == "bridge":
        # The bridge authenticates each message with its v2 HMAC signature.
        request.state.principal = BRIDGE
        _rate(request, rt, pol, f"bridge:{_client(request)}")
        return
    if not rt.enforced:
        request.state.principal = INSECURE_DEV
        return
    if not rt.configured:
        raise AppError(
            "security_not_configured",
            "authentication is enforced but no security database is configured",
            503,
        )
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    principal = None
    if scheme.lower() == "bearer" and token:
        principal = rt.identity.resolve(token.strip())
    if principal is None:
        _rate(request, rt, R("public", None, "read", "auth", False), f"ip:{_client(request)}")
        err = _deny(
            request,
            rt,
            ANONYMOUS,
            pol,
            "unauthenticated",
            "a valid bearer token is required",
            401,
            "auth_failure",
        )
        raise err
    request.state.principal = principal
    if pol.permission != "self":
        try:
            authorize(principal, pol.permission or "")
        except Denied as exc:
            raise _deny(
                request,
                rt,
                principal,
                pol,
                exc.code,
                f"{principal.kind} {principal.name or principal.id} lacks {pol.permission}",
                403,
                "authorization_denied",
            ) from None
    _rate(request, rt, pol, principal.id)
    if pol.idempotency_required:
        await _idempotency(request, rt, principal)


def _rate(request: Request, rt: Any, pol: R, key: str) -> None:
    if not rt.enforced:
        return
    ok, retry = rt.rate.hit(f"{pol.rate}|{key}", _limit(rt, pol.rate))
    if not ok:
        rt.record(
            "rate_limited",
            subject=key,
            request_id=str(getattr(request.state, "request_id", "")),
            detail={"class": pol.rate},
        )
        raise AppError(
            "rate_limited", f"too many requests; retry in {retry}s", 429, {"retry_after_s": retry}
        )


async def _idempotency(request: Request, rt: Any, principal: Principal) -> None:
    key = request.headers.get("idempotency-key", "")
    if not _SAFE_ID.fullmatch(key):
        raise AppError(
            "idempotency_key_required",
            "this operation needs an Idempotency-Key header (8-128 of A-Z a-z 0-9 . _ : -)",
            428,
        )
    body = await request.body()
    rid = sha256_hex(f"{principal.id}|{key}")
    bh = sha256_hex(request.method.encode() + b" " + request.url.path.encode() + b"\n" + body)
    store = rt.store
    try:
        with store.tx() as s:
            s.add(
                SecIdempotency(
                    id=rid,
                    principal=principal.id[:120],
                    method=request.method,
                    path=request.url.path[:400],
                    body_hash=bh,
                    created_at=time.time(),
                )
            )
    except IntegrityError:
        with store.tx() as s:
            row = s.get(SecIdempotency, rid)
            if row is None:
                raise AppError("idempotency_conflict", "retry the request", 409) from None
            if row.body_hash != bh:
                raise AppError(
                    "idempotency_key_reused",
                    "this Idempotency-Key was used for a different request",
                    409,
                ) from None
            if row.status_code == 0:
                raise AppError(
                    "idempotency_in_progress", "the first request with this key is running", 409
                ) from None
            if row.response == WITHHELD:
                raise AppError(
                    "idempotency_secret_withheld",
                    f"the first request finished with status {row.status_code}; its response "
                    "held a one-time secret that is not stored and cannot be shown again",
                    409,
                ) from None
            raise IdempotentReplay(row.status_code, row.response) from None
    request.state.idempotency_record = rid


# ------------------------------------------------------------------ ASGI layer
class BodyTooLarge(Exception):
    pass


SECURITY_HEADERS = [
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"no-referrer"),
    (b"cross-origin-resource-policy", b"same-origin"),
    (b"permissions-policy", b"camera=(), microphone=(), geolocation=()"),
]
API_CSP = b"default-src 'none'; frame-ancestors 'none'"


class SecurityMiddleware:
    def __init__(self, app: Any, *, get_runtime: Any) -> None:
        self.app = app
        self.get_runtime = get_runtime

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        rt = self.get_runtime()
        settings = rt.settings
        headers = [(k, v) for k, v in scope["headers"] if k != b"cookie"]
        scope["headers"] = headers  # no ambient credentials reach any handler
        hdr = {k.decode("latin-1"): v.decode("latin-1") for k, v in headers}
        origin = hdr.get("origin")
        allowed = {o.strip() for o in settings.cors_origins.split(",") if o.strip()}
        cors_ok = origin is not None and origin in allowed
        path = scope.get("path", "")

        if scope["method"] == "OPTIONS" and origin and "access-control-request-method" in hdr:
            if not cors_ok:
                await _plain(
                    send, 403, {"error": {"code": "cors_refused", "message": "origin not allowed"}}
                )
                return
            await send(
                {
                    "type": "http.response.start",
                    "status": 204,
                    "headers": [
                        (b"access-control-allow-origin", origin.encode()),
                        (b"access-control-allow-methods", b"GET, POST, PUT, DELETE"),
                        (
                            b"access-control-allow-headers",
                            b"authorization, content-type, idempotency-key, x-request-id, "
                            b"x-correlation-id",
                        ),
                        (b"access-control-max-age", b"600"),
                        (b"vary", b"Origin"),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": b""})
            return

        limit = settings.max_request_bytes
        declared = hdr.get("content-length")
        if declared is not None:
            try:
                too_big = int(declared) > limit
            except ValueError:
                too_big = True
            if too_big:
                await _plain(
                    send,
                    413,
                    {"error": {"code": "too_large", "message": f"request body over {limit} bytes"}},
                )
                return
        elif scope["method"] in ("POST", "PUT", "PATCH", "DELETE"):
            # No Content-Length (chunked): read up to the limit here, because an
            # error raised while FastAPI reads the body would become a 400.
            chunks: list[bytes] = []
            total = 0
            while True:
                msg = await receive()
                if msg["type"] != "http.request":
                    return  # the client went away
                chunk = msg.get("body", b"")
                total += len(chunk)
                if total > limit:
                    await _plain(
                        send,
                        413,
                        {
                            "error": {
                                "code": "too_large",
                                "message": f"request body over {limit} bytes",
                            }
                        },
                    )
                    return
                chunks.append(chunk)
                if not msg.get("more_body", False):
                    break
            buffered = b"".join(chunks)
            original = receive
            delivered = False

            async def replay_receive() -> dict:
                nonlocal delivered
                if not delivered:
                    delivered = True
                    return {"type": "http.request", "body": buffered, "more_body": False}
                return await original()

            receive = replay_receive
        seen = 0

        async def limited_receive() -> dict:
            nonlocal seen
            msg = await receive()
            if msg["type"] == "http.request":
                seen += len(msg.get("body", b""))
                if seen > limit:
                    raise BodyTooLarge()
            return msg

        corr = hdr.get("x-correlation-id", "")
        state = scope.setdefault("state", {})
        captured: dict[str, Any] = {"status": 0, "body": [], "size": 0, "started": False}

        async def wrapped_send(msg: dict) -> None:
            if msg["type"] == "http.response.start":
                captured["status"] = msg["status"]
                captured["started"] = True
                extra = list(SECURITY_HEADERS)
                if not path.startswith(("/api/v1/docs", "/docs/")):
                    extra += [
                        (b"content-security-policy", API_CSP),
                        (b"cache-control", b"no-store"),
                    ]
                if settings.app_env == "production":
                    extra.append(
                        (b"strict-transport-security", b"max-age=31536000; includeSubDomains")
                    )
                if cors_ok:
                    extra += [
                        (b"access-control-allow-origin", origin.encode()),
                        (b"vary", b"Origin"),
                    ]
                cid = state.get("correlation_id")
                if cid:
                    extra.append((b"x-correlation-id", str(cid).encode()))
                msg = dict(msg)
                msg["headers"] = list(msg.get("headers", [])) + extra
            elif msg["type"] == "http.response.body" and state.get("idempotency_record"):
                if captured["size"] < MAX_STORED_RESPONSE:
                    chunk = msg.get("body", b"")
                    captured["body"].append(chunk)
                    captured["size"] += len(chunk)
            await send(msg)

        # Correlation id: caller-supplied when safe, else the request id.
        if _CORR.fullmatch(corr):
            state["correlation_id"] = corr
        try:
            await self.app(scope, limited_receive, wrapped_send)
        except BodyTooLarge:
            if not captured["started"]:
                await _plain(
                    send,
                    413,
                    {"error": {"code": "too_large", "message": f"request body over {limit} bytes"}},
                )
            self._finish(rt, scope, state, 413, captured)
            return
        except BaseException:
            # An unhandled error still releases the idempotency key and is audited.
            self._finish(rt, scope, state, 500, captured)
            raise
        self._finish(rt, scope, state, captured["status"], captured)

    def _finish(self, rt: Any, scope: dict, state: dict, status: int, captured: dict) -> None:
        rec = state.get("idempotency_record")
        if rec and rt.store is not None:
            try:
                with rt.store.tx() as s:
                    row = s.get(SecIdempotency, rec)
                    if row is not None:
                        if status >= 500 or captured["size"] >= MAX_STORED_RESPONSE:
                            s.delete(row)  # not replayable: a retry runs again
                        else:
                            row.status_code = status
                            text = b"".join(captured["body"]).decode("utf-8", "replace")
                            route = scope.get("route")
                            key = (scope["method"], getattr(route, "path", ""))
                            if key in ONE_TIME_SECRET_ROUTES or contains_secret(text):
                                text = WITHHELD
                            row.response = text
            except Exception:
                log.exception("idempotency record %s not stored", rec[:12])
        pol = state.get("policy")
        principal = state.get("principal")
        if pol is None or principal is None or not pol.audit or state.get("denied"):
            return
        route = scope.get("route")
        rid = str(state.get("request_id", ""))
        rt.audit(
            actor=principal.id,
            actor_type=principal.kind,
            action=f"{scope['method']} {getattr(route, 'path', scope.get('path', ''))}",
            resource=scope.get("path", "")[:300],
            decision="allow" if status < 400 else "error",
            reason=f"status {status}",
            request_id=rid,
            correlation_id=str(state.get("correlation_id", rid)),
            detail={"status": status, "permission": pol.permission, "mutation": pol.mutation},
        )


async def _plain(send: Any, status: int, body: dict) -> None:
    raw = json.dumps(body).encode()
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [(b"content-type", b"application/json"), *SECURITY_HEADERS],
        }
    )
    await send({"type": "http.response.body", "body": raw})


def json_error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message}})


def acting_identity(request: Any, claimed: str) -> str:
    """The identity to record for a decision. An authenticated user or
    service is recorded as itself, whatever name the body carries; without
    authentication (local development) the claimed name is kept, labelled."""
    principal = getattr(request.state, "principal", None)
    if principal is not None and principal.kind in ("user", "service"):
        return str(principal.id)
    return f"unauthenticated:{claimed}"
