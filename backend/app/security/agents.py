"""Agent Permission Registry.

Every agent (Phase 04 catalogue agents) and every workflow task (Phase 10
registry, as ``task:<id>``) has a declared policy. The code-declared policy is
the ceiling: an administrator may publish a narrower version, never a wider
one. Temporary widening is an explicit grant from a human, with an expiry,
and never for a prohibited operation.

``check`` is called by the engines immediately before execution (agent model
call, agent tool call, every workflow step claim, which covers resume and
reassignment to another worker). It reads kill switches, policy, grants and
budget from the database every time, so a revocation or kill takes effect on
the next call.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select

from ai.core.governance import PROHIBITED_OPERATIONS, GovernanceDenied
from app.security.crypto import sha256_hex
from app.security.store import (
    SecAgentGrant,
    SecAgentKill,
    SecAgentPolicy,
    SecAgentUsage,
    SecurityStore,
    canonical,
)

MAX_GRANT_S = 30 * 86400
NETWORK_POLICIES = ("none", "provider_only", "public_http_readonly")


@dataclass(frozen=True)
class AgentPolicy:
    agent_id: str
    kind: str  # catalogue_agent | workflow_task
    description: str
    operations: tuple[str, ...]
    tools: tuple[str, ...] = ()
    data_sources: tuple[str, ...] = ()
    access: str = "read"  # read | read_write (scoped to its own run or account)
    network: str = "none"
    calls_per_day: int = 2000
    seconds_per_day: float = 6 * 3600.0
    timeout_s: float = 120.0
    max_retries: int = 2
    workflow_types: tuple[str, ...] = ()
    approvals: tuple[str, ...] = ()
    prohibited: tuple[str, ...] = field(default=PROHIBITED_OPERATIONS)

    @property
    def identity(self) -> str:
        return f"agent:{self.agent_id}"

    def as_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["identity"] = self.identity
        d["role"] = "agent"
        return d


def catalogue_policies() -> list[AgentPolicy]:
    from ai.agents.catalog import AGENTS

    out = []
    for a in AGENTS:
        tools = tuple(t for t in a.allowed_tools if t not in PROHIBITED_OPERATIONS)
        out.append(
            AgentPolicy(
                agent_id=a.agent_id,
                kind="catalogue_agent",
                description=a.description,
                operations=("model.call", *(f"tool:{t}" for t in tools)),
                tools=tools,
                data_sources=("run_workspace",),
                access="read",
                network="provider_only",
                calls_per_day=2000,
                timeout_s=120.0,
                max_retries=1,
                workflow_types=("agents.run",),
                approvals=("tool:files.delete",),
            )
        )
    return out


def infinity_policies() -> list[AgentPolicy]:
    """Infinity M12 council roles. Their code contract is the ceiling."""
    from research.infinity.agents import ROLES

    return [
        AgentPolicy(
            agent_id=r.agent_id,
            kind="infinity_role",
            description=r.description,
            operations=tuple(o for o in r.allowed_ops if o not in PROHIBITED_OPERATIONS),
            data_sources=("idea_records", "dataset_metadata", "knowledge_graph"),
            access="read_write",  # writes only its own contribution record
            network="provider_only" if r.provider != "none" else "none",
            calls_per_day=r.calls_per_day,
            timeout_s=r.timeout_s,
            max_retries=r.max_retries,
            workflow_types=("infinity.idea_review",),
            prohibited=r.forbidden_ops,
        )
        for r in ROLES
    ]


def task_policies(registry: Any) -> list[AgentPolicy]:
    out = []
    for task_id in registry.ids():
        spec = registry.get(task_id)
        if spec is None:
            continue
        perms = set(spec.permissions)
        net = (
            "public_http_readonly"
            if "network_read" in perms
            else ("provider_only" if "model_call" in perms else "none")
        )
        writes = perms & {"memory_write", "paper_trading", "research_compute"}
        out.append(
            AgentPolicy(
                agent_id=f"task:{spec.id}",
                kind="workflow_task",
                description=spec.description,
                operations=("workflow.task",),
                data_sources=tuple(sorted(perms - {"none"})),
                access="read_write" if writes else "read",
                network=net,
                calls_per_day=20_000,
                seconds_per_day=24 * 3600.0,
                timeout_s=spec.timeout_s,
                max_retries=3 if spec.retryable else 0,
                workflow_types=(spec.id,),
                approvals=("workflow.approval",) if spec.approval_required else (),
            )
        )
    return out


class AgentRegistry:
    def __init__(
        self,
        store: SecurityStore,
        *,
        audit: Callable[..., Any] | None = None,
        monitor: Any = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.store = store
        self.audit = audit
        self.monitor = monitor
        self.clock = clock
        self._declared: dict[str, AgentPolicy] = {p.agent_id: p for p in catalogue_policies()}
        for p in infinity_policies():
            self._declared.setdefault(p.agent_id, p)

    def register_tasks(self, registry: Any) -> None:
        for p in task_policies(registry):
            self._declared.setdefault(p.agent_id, p)

    # ------------------------------------------------------------ policies
    def declared(self, agent_id: str) -> AgentPolicy | None:
        return self._declared.get(agent_id)

    def effective(self, agent_id: str) -> tuple[AgentPolicy | None, int]:
        """Declared policy, narrowed by the latest published version."""
        base = self._declared.get(agent_id)
        if base is None:
            return None, 0
        with self.store.tx() as s:
            row = s.scalars(
                select(SecAgentPolicy)
                .where(SecAgentPolicy.agent_id == agent_id)
                .order_by(SecAgentPolicy.version.desc())
                .limit(1)
            ).first()
            if row is None:
                return base, 0
            if sha256_hex(row.body) != row.body_hash:
                # A tampered policy row is not trusted: version -1 makes check() refuse.
                return base, -1
            body = json.loads(row.body)
            version = row.version
        return self._narrow(base, body), version

    @staticmethod
    def _narrow(base: AgentPolicy, body: dict[str, Any]) -> AgentPolicy:
        ops = tuple(o for o in body.get("operations", base.operations) if o in base.operations)
        tools = tuple(t for t in body.get("tools", base.tools) if t in base.tools)
        return replace(
            base,
            operations=ops,
            tools=tools,
            calls_per_day=min(
                int(body.get("calls_per_day", base.calls_per_day)), base.calls_per_day
            ),
            seconds_per_day=min(
                float(body.get("seconds_per_day", base.seconds_per_day)), base.seconds_per_day
            ),
            timeout_s=min(float(body.get("timeout_s", base.timeout_s)), base.timeout_s),
            max_retries=min(int(body.get("max_retries", base.max_retries)), base.max_retries),
        )

    def publish(
        self, agent_id: str, body: dict[str, Any], actor: str, reason: str
    ) -> dict[str, Any]:
        """Publish a narrower policy version. Anything beyond the ceiling is refused."""
        base = self._declared.get(agent_id)
        if base is None:
            raise KeyError(agent_id)
        allowed = {
            "operations",
            "tools",
            "calls_per_day",
            "seconds_per_day",
            "timeout_s",
            "max_retries",
        }
        extra = set(body) - allowed
        if extra:
            raise ValueError(f"fields that cannot be set: {', '.join(sorted(extra))}")
        for op in body.get("operations", []):
            if op in PROHIBITED_OPERATIONS or op.removeprefix("tool:") in PROHIBITED_OPERATIONS:
                raise GovernanceDenied("prohibited", f"{op} is prohibited for every agent")
            if op not in base.operations:
                raise GovernanceDenied("beyond_ceiling", f"{op} is not in the declared policy")
        for t in body.get("tools", []):
            if t not in base.tools:
                raise GovernanceDenied("beyond_ceiling", f"tool {t} is not in the declared policy")
        for k in ("calls_per_day", "seconds_per_day", "timeout_s", "max_retries"):
            if k in body and float(body[k]) > float(getattr(base, k)):
                raise GovernanceDenied("beyond_ceiling", f"{k} may only be lowered")
            if k in body and float(body[k]) < 0:
                raise ValueError(f"{k} must not be negative")
        if len(reason.strip()) < 5:
            raise ValueError("a reason of at least 5 characters is required")
        text = canonical(body)
        with self.store.tx() as s:
            last = s.scalars(
                select(SecAgentPolicy)
                .where(SecAgentPolicy.agent_id == agent_id)
                .order_by(SecAgentPolicy.version.desc())
                .limit(1)
            ).first()
            version = (last.version + 1) if last else 1
            s.add(
                SecAgentPolicy(
                    agent_id=agent_id,
                    version=version,
                    body=text,
                    body_hash=sha256_hex(text),
                    created_by=actor,
                    reason=reason.strip()[:2000],
                    created_at=self.clock(),
                )
            )
        return {
            "agent_id": agent_id,
            "version": version,
            "policy": self._narrow(base, body).as_dict(),
        }

    # ------------------------------------------------------------ grants
    def grant(
        self,
        agent_id: str,
        capability: str,
        ttl_s: float,
        actor_id: str,
        actor_kind: str,
        reason: str,
    ) -> dict[str, Any]:
        if actor_kind != "user":
            # Agents, services, workers and models never grant capabilities.
            raise GovernanceDenied("self_grant", "only a human user can grant an agent capability")
        if actor_id in (f"agent:{agent_id}", agent_id):
            raise GovernanceDenied("self_grant", "an agent cannot grant itself")
        base = self._declared.get(agent_id)
        if base is None:
            raise KeyError(agent_id)
        cap = capability.strip()
        if cap in PROHIBITED_OPERATIONS or cap.removeprefix("tool:") in PROHIBITED_OPERATIONS:
            raise GovernanceDenied("prohibited", f"{cap} is prohibited for every agent")
        if cap not in base.operations:
            # A grant re-enables something the ceiling allows but a narrower
            # version removed; it never adds a new kind of power.
            raise GovernanceDenied("beyond_ceiling", f"{cap} is not in the declared policy")
        if not 60 <= ttl_s <= MAX_GRANT_S:
            raise ValueError(f"ttl must be 60..{MAX_GRANT_S} seconds")
        if len(reason.strip()) < 5:
            raise ValueError("a reason of at least 5 characters is required")
        now = self.clock()
        with self.store.tx() as s:
            g = SecAgentGrant(
                agent_id=agent_id,
                capability=cap,
                granted_by=actor_id,
                reason=reason.strip()[:2000],
                created_at=now,
                expires_at=now + ttl_s,
            )
            s.add(g)
            s.flush()
            return self._grant_view(g, now)

    def revoke_grant(self, grant_id: str, actor_id: str) -> dict[str, Any]:
        now = self.clock()
        with self.store.tx() as s:
            g = s.get(SecAgentGrant, grant_id)
            if g is None:
                raise KeyError(grant_id)
            if g.revoked_at is None:
                g.revoked_at, g.revoked_by = now, actor_id
            return self._grant_view(g, now)

    @staticmethod
    def _grant_view(g: SecAgentGrant, now: float) -> dict[str, Any]:
        return {
            "id": g.id,
            "agent_id": g.agent_id,
            "capability": g.capability,
            "granted_by": g.granted_by,
            "reason": g.reason,
            "created_at": g.created_at,
            "expires_at": g.expires_at,
            "revoked_at": g.revoked_at,
            "revoked_by": g.revoked_by,
            "state": "revoked"
            if g.revoked_at
            else ("expired" if g.expires_at <= now else "active"),
        }

    def grants(self, agent_id: str | None = None) -> list[dict[str, Any]]:
        now = self.clock()
        with self.store.tx() as s:
            q = select(SecAgentGrant)
            if agent_id:
                q = q.where(SecAgentGrant.agent_id == agent_id)
            return [
                self._grant_view(g, now)
                for g in s.scalars(q.order_by(SecAgentGrant.created_at.desc()).limit(500))
            ]

    def _active_grant(self, s: Any, agent_id: str, op: str, now: float) -> bool:
        return (
            s.scalars(
                select(SecAgentGrant).where(
                    SecAgentGrant.agent_id == agent_id,
                    SecAgentGrant.capability == op,
                    SecAgentGrant.revoked_at.is_(None),
                    SecAgentGrant.expires_at > now,
                )
            ).first()
            is not None
        )

    # ------------------------------------------------------------ kill switches
    def set_kill(
        self, scope: str, target: str, engaged: bool, actor: str, reason: str
    ) -> dict[str, Any]:
        if scope not in ("global", "agent"):
            raise ValueError("scope must be global or agent")
        if scope == "agent" and target not in self._declared:
            raise KeyError(target)
        if len(reason.strip()) < 5:
            raise ValueError("a reason of at least 5 characters is required")
        with self.store.tx() as s:
            s.add(
                SecAgentKill(
                    scope=scope,
                    target="*" if scope == "global" else target,
                    engaged=engaged,
                    reason=reason.strip()[:2000],
                    actor=actor,
                    at=self.clock(),
                )
            )
        return self.kill_state()

    def kill_state(self) -> dict[str, Any]:
        latest: dict[tuple[str, str], SecAgentKill] = {}
        with self.store.tx() as s:
            for k in s.scalars(select(SecAgentKill).order_by(SecAgentKill.at)):
                latest[(k.scope, k.target)] = k
            items = [
                {
                    "scope": sc,
                    "target": t,
                    "engaged": k.engaged,
                    "reason": k.reason,
                    "actor": k.actor,
                    "at": k.at,
                }
                for (sc, t), k in latest.items()
            ]
        return {
            "global_engaged": any(i["engaged"] for i in items if i["scope"] == "global"),
            "agents_engaged": sorted(
                i["target"] for i in items if i["scope"] == "agent" and i["engaged"]
            ),
            "switches": items,
        }

    def _killed(self, s: Any, agent_id: str) -> str | None:
        for scope, target in (("global", "*"), ("agent", agent_id)):
            k = s.scalars(
                select(SecAgentKill)
                .where(SecAgentKill.scope == scope, SecAgentKill.target == target)
                .order_by(SecAgentKill.at.desc())
                .limit(1)
            ).first()
            if k is not None and k.engaged:
                return "global_kill" if scope == "global" else "agent_kill"
        return None

    # ------------------------------------------------------------ the check
    def check(self, agent_id: str, operation: str, context: dict[str, Any] | None = None) -> None:
        ctx = context or {}
        try:
            self._check(agent_id, operation)
        except GovernanceDenied as exc:
            self._usage(agent_id, denied=True)
            self._note(agent_id, operation, "deny", exc.code, ctx)
            if self.monitor is not None:
                kind = {
                    "prohibited": "agent_prohibited",
                    "policy_integrity": "audit_integrity",
                }.get(exc.code, "agent_denied")
                self.monitor.record(
                    kind,
                    subject=agent_id,
                    actor=f"agent:{agent_id}",
                    detail={"operation": operation, "code": exc.code},
                )
            raise
        self._usage(agent_id, denied=False)
        self._note(agent_id, operation, "allow", "", ctx)

    def _check(self, agent_id: str, operation: str) -> None:
        if (
            operation in PROHIBITED_OPERATIONS
            or operation.removeprefix("tool:") in PROHIBITED_OPERATIONS
        ):
            raise GovernanceDenied("prohibited", f"{operation} is prohibited for every agent")
        policy, version = self.effective(agent_id)
        if policy is None:
            raise GovernanceDenied("no_policy", f"{agent_id} has no declared policy")
        if version == -1:
            # The published version does not match its hash. Falling back to the
            # declared ceiling would widen what an administrator narrowed: refuse.
            raise GovernanceDenied(
                "policy_integrity", f"{agent_id}'s published policy fails its hash check"
            )
        now = self.clock()
        with self.store.tx() as s:
            killed = self._killed(s, agent_id)
            if killed:
                raise GovernanceDenied(killed, f"{agent_id} is stopped by a kill switch")
            if operation not in policy.operations and not self._active_grant(
                s, agent_id, operation, now
            ):
                raise GovernanceDenied("not_permitted", f"{agent_id} may not {operation}")
            u = s.scalars(
                select(SecAgentUsage).where(
                    SecAgentUsage.agent_id == agent_id, SecAgentUsage.day == _day(now)
                )
            ).first()
            if u is not None and (
                u.calls >= policy.calls_per_day or u.seconds >= policy.seconds_per_day
            ):
                raise GovernanceDenied("budget_exhausted", f"{agent_id} used its daily budget")

    def _usage(self, agent_id: str, *, denied: bool, seconds: float = 0.0) -> None:
        day = _day(self.clock())
        for _ in range(3):
            try:
                with self.store.tx() as s:
                    u = s.scalars(
                        select(SecAgentUsage).where(
                            SecAgentUsage.agent_id == agent_id, SecAgentUsage.day == day
                        )
                    ).first()
                    if u is None:
                        u = SecAgentUsage(
                            agent_id=agent_id[:120], day=day, calls=0, denied=0, seconds=0.0
                        )
                        s.add(u)
                    if denied:
                        u.denied += 1
                    else:
                        u.calls += 1
                    u.seconds += seconds
                return
            except Exception:  # unique race on first use of the day; retry
                continue

    def add_seconds(self, agent_id: str, seconds: float) -> None:
        day = _day(self.clock())
        with self.store.tx() as s:
            u = s.scalars(
                select(SecAgentUsage).where(
                    SecAgentUsage.agent_id == agent_id, SecAgentUsage.day == day
                )
            ).first()
            if u is not None:
                u.seconds += max(0.0, seconds)

    def _note(
        self, agent_id: str, operation: str, decision: str, code: str, ctx: dict[str, Any]
    ) -> None:
        if self.audit is None:
            return
        # Allowed model calls are frequent; they are counted in usage. Tool
        # calls, task claims and every denial are audited.
        if decision == "allow" and operation == "model.call":
            return
        self.audit(
            actor=f"agent:{agent_id}",
            actor_type="agent",
            action=f"agent.{operation}",
            resource=str(ctx.get("resource", ""))[:300],
            decision=decision,
            reason=code,
            correlation_id=str(ctx.get("correlation_id", ""))[:64],
            detail={
                k: v for k, v in ctx.items() if k in ("worker", "attempt", "run_id", "step_id")
            },
        )

    def usage(self, day: str | None = None) -> list[dict[str, Any]]:
        d = day or _day(self.clock())
        with self.store.tx() as s:
            return [
                {
                    "agent_id": u.agent_id,
                    "day": u.day,
                    "calls": u.calls,
                    "denied": u.denied,
                    "seconds": round(u.seconds, 3),
                }
                for u in s.scalars(select(SecAgentUsage).where(SecAgentUsage.day == d))
            ]

    def list(self) -> list[dict[str, Any]]:
        out = []
        kills = self.kill_state()
        for aid in sorted(self._declared):
            pol, version = self.effective(aid)
            assert pol is not None
            d = pol.as_dict()
            d["policy_version"] = version
            d["policy_tampered"] = version == -1
            d["killed"] = kills["global_engaged"] or aid in kills["agents_engaged"]
            out.append(d)
        return out


def _day(now: float) -> str:
    return datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%d")
