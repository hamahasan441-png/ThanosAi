"""Security events, detectors and the incident registry.

An event is one observation (an auth failure, a bad signature). Detectors turn
events into incidents: a threshold within a window, or a single event whose
kind is serious by itself. Incidents are deduplicated by fingerprint: a repeat
raises the count of the open incident rather than opening a new one.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from sqlalchemy import select

from app.security.crypto import sha256_hex
from app.security.redaction import redact_obj
from app.security.store import SecEvent, SecEvidence, SecIncident, SecurityStore, canonical

SEVERITIES = ("info", "low", "medium", "high", "critical")
INCIDENT_STATES = ("open", "acknowledged", "escalated", "resolved")
_log = logging.getLogger("thanos.security")


@dataclass(frozen=True)
class Detector:
    kind: str
    severity: str
    threshold: int  # events of this kind (same fingerprint) within window_s
    window_s: float
    title: str


# One table so the dashboard and docs can list every detector.
DETECTORS: dict[str, Detector] = {
    d.kind: d
    for d in (
        Detector("auth_failure", "medium", 5, 300, "Repeated authentication failures"),
        Detector("account_locked", "medium", 1, 0, "Account locked after failed logins"),
        Detector("privilege_escalation", "high", 1, 0, "Privilege escalation attempt"),
        Detector("authorization_denied", "low", 20, 300, "Repeated authorization denials"),
        Detector("invalid_signature", "high", 3, 300, "Invalid MT5 bridge signatures"),
        Detector("replay", "high", 1, 0, "Replayed request or message"),
        Detector("agent_denied", "medium", 5, 600, "Agent attempted operations outside its policy"),
        Detector("agent_prohibited", "high", 1, 0, "Agent attempted a prohibited operation"),
        Detector("audit_integrity", "critical", 1, 0, "Audit chain verification failed"),
        Detector("secret_exposure", "critical", 1, 0, "Secret-shaped value detected in output"),
        Detector("workflow_abnormal", "medium", 3, 900, "Abnormal workflow failures"),
        Detector(
            "unexpected_terminal", "high", 1, 0, "Message from an unknown or revoked MT5 terminal"
        ),
        Detector("kill_switch_change", "medium", 1, 0, "Kill switch released or changed"),
        Detector("live_trading_attempt", "critical", 1, 0, "Attempt to enable live trading"),
        Detector("rate_limited", "low", 10, 300, "Rate limit exceeded repeatedly"),
        Detector("governance_block", "medium", 1, 0, "Trading governance blocked an action"),
        Detector("recovery_failed", "high", 1, 0, "Self-healing action failed"),
        Detector("backup_failed", "high", 1, 0, "Backup or restore verification failed"),
    )
}


class Notifier(Protocol):
    def notify(self, incident: dict[str, Any]) -> None: ...


class LogNotifier:
    """Default notifier: one structured log line. No external delivery is
    configured in this build; a webhook or pager notifier plugs in here."""

    def __init__(self) -> None:
        self.sent: list[str] = []

    def notify(self, incident: dict[str, Any]) -> None:
        self.sent.append(incident["id"])
        _log.warning(
            "security incident %s severity=%s kind=%s count=%s",
            incident["id"],
            incident["severity"],
            incident["kind"],
            incident["count"],
        )


def _incident(i: SecIncident) -> dict[str, Any]:
    return {
        "id": i.id,
        "fingerprint": i.fingerprint,
        "kind": i.kind,
        "severity": i.severity,
        "status": i.status,
        "title": i.title,
        "first_at": i.first_at,
        "last_at": i.last_at,
        "count": i.count,
        "acked_by": i.acked_by,
        "acked_at": i.acked_at,
        "escalated_at": i.escalated_at,
        "resolved_by": i.resolved_by,
        "resolved_at": i.resolved_at,
        "resolution": i.resolution,
    }


class MonitoringService:
    def __init__(
        self,
        store: SecurityStore,
        notifier: Notifier | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.store = store
        self.notifier = notifier or LogNotifier()
        self.clock = clock

    def record(
        self,
        kind: str,
        *,
        subject: str = "",
        actor: str = "",
        request_id: str = "",
        detail: dict[str, Any] | None = None,
        severity: str | None = None,
    ) -> dict[str, Any] | None:
        """Store an event; return the incident it opened or updated, if any."""
        det = DETECTORS.get(kind)
        sev = severity or (det.severity if det else "info")
        if sev not in SEVERITIES:
            sev = "info"
        fp = sha256_hex(f"{kind}|{subject}")
        now = self.clock()
        body = canonical(redact_obj(detail or {}))[:8000]
        with self.store.tx() as s:
            ev = SecEvent(
                at=now,
                kind=kind[:64],
                severity=sev,
                fingerprint=fp,
                actor=actor[:120],
                request_id=request_id[:64],
                detail=body,
            )
            s.add(ev)
            s.flush()
            event_id = ev.id
        if det is None:
            return None
        if det.threshold > 1:
            n = self.store.count(
                SecEvent, SecEvent.fingerprint == fp, SecEvent.at >= now - det.window_s
            )
            if n < det.threshold:
                return None
        return self._open(det, fp, subject, sev, now, event_id, body)

    def _open(
        self,
        det: Detector,
        fp: str,
        subject: str,
        severity: str,
        now: float,
        event_id: str,
        body: str,
    ) -> dict[str, Any]:
        notify = False
        with self.store.tx() as s:
            inc = s.scalars(
                select(SecIncident).where(
                    SecIncident.fingerprint == fp, SecIncident.status != "resolved"
                )
            ).first()
            if inc is None:
                inc = SecIncident(
                    fingerprint=fp,
                    kind=det.kind,
                    severity=severity,
                    title=f"{det.title}{': ' + subject[:200] if subject else ''}",
                    first_at=now,
                    last_at=now,
                    count=1,
                )
                s.add(inc)
                s.flush()
                notify = True
            else:
                inc.count += 1
                inc.last_at = now
                if SEVERITIES.index(severity) > SEVERITIES.index(inc.severity):
                    inc.severity = severity
                    notify = True
            s.add(
                SecEvidence(
                    incident_id=inc.id,
                    at=now,
                    event_id=event_id,
                    body=body,
                    sha256=sha256_hex(body),
                )
            )
            out = _incident(inc)
        if notify:
            try:
                self.notifier.notify(out)
            except Exception:  # a notifier outage must not lose the incident
                _log.exception("notifier failed for incident %s", out["id"])
        return out

    # ------------------------------------------------------------ queries
    def events(self, limit: int = 200, kind: str | None = None) -> list[dict[str, Any]]:
        with self.store.tx() as s:
            q = select(SecEvent)
            if kind:
                q = q.where(SecEvent.kind == kind)
            return [
                {
                    "id": e.id,
                    "at": e.at,
                    "kind": e.kind,
                    "severity": e.severity,
                    "actor": e.actor,
                    "request_id": e.request_id,
                    "detail": json.loads(e.detail),
                }
                for e in s.scalars(q.order_by(SecEvent.at.desc()).limit(min(limit, 1000)))
            ]

    def incidents(self, status: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        with self.store.tx() as s:
            q = select(SecIncident)
            if status:
                q = q.where(SecIncident.status == status)
            return [
                _incident(i) for i in s.scalars(q.order_by(SecIncident.last_at.desc()).limit(limit))
            ]

    def incident(self, incident_id: str) -> dict[str, Any]:
        with self.store.tx() as s:
            i = s.get(SecIncident, incident_id)
            if i is None:
                raise KeyError(incident_id)
            out = _incident(i)
            out["evidence"] = [
                {
                    "id": e.id,
                    "at": e.at,
                    "event_id": e.event_id,
                    "sha256": e.sha256,
                    "body": json.loads(e.body),
                }
                for e in s.scalars(
                    select(SecEvidence)
                    .where(SecEvidence.incident_id == incident_id)
                    .order_by(SecEvidence.at.desc())
                    .limit(50)
                )
            ]
            return out

    def transition(
        self, incident_id: str, action: str, actor: str, note: str = ""
    ) -> dict[str, Any]:
        """acknowledge | escalate | resolve. A resolved incident is final; a
        repeat of its fingerprint opens a new one. Resolution needs a note."""
        now = self.clock()
        with self.store.tx() as s:
            i = s.get(SecIncident, incident_id)
            if i is None:
                raise KeyError(incident_id)
            if i.status == "resolved":
                raise ValueError("the incident is resolved")
            if action == "acknowledge":
                i.status, i.acked_by, i.acked_at = "acknowledged", actor, now
            elif action == "escalate":
                i.status, i.escalated_at = "escalated", now
                if SEVERITIES.index(i.severity) < SEVERITIES.index("high"):
                    i.severity = "high"
            elif action == "resolve":
                if len(note.strip()) < 5:
                    raise ValueError("a resolution note of at least 5 characters is required")
                i.status, i.resolved_by, i.resolved_at = "resolved", actor, now
                i.resolution = note.strip()[:4000]
            else:
                raise ValueError(f"unknown action {action!r}")
            out = _incident(i)
        if action == "escalate":
            self.notifier.notify(out)
        return out

    def summary(self) -> dict[str, Any]:
        open_ = self.incidents(limit=1000)
        active = [i for i in open_ if i["status"] != "resolved"]
        by_sev = {sev: sum(1 for i in active if i["severity"] == sev) for sev in SEVERITIES}
        since = self.clock() - 86400
        return {
            "open_incidents": len(active),
            "by_severity": by_sev,
            "events_24h": self.store.count(SecEvent, SecEvent.at >= since),
            "auth_failures_24h": self.store.count(
                SecEvent, SecEvent.at >= since, SecEvent.kind == "auth_failure"
            ),
            "detectors": [d.__dict__ for d in DETECTORS.values()],
        }
