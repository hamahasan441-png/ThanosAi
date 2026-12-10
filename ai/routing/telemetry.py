"""Observed provider health: latency, failures, rate-limit cooldowns.

Everything here is observed in this process, never declared. A model that
was never called is ``unknown``, not healthy. Nothing is persisted: a
restart forgets latency and cooldowns (live-test outcomes are stored as
records by the backend instead).
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass

HEALTH_STATES = ("unknown", "healthy", "degraded", "cooling_down", "failing")
DEFAULT_COOLDOWN_S = 30.0
MAX_COOLDOWN_S = 600.0
_EWMA = 0.3


@dataclass
class ModelStats:
    provider: str
    model: str
    calls: int = 0
    successes: int = 0
    failures: int = 0
    consecutive_failures: int = 0
    last_success_at: float | None = None
    last_failure_at: float | None = None
    last_error_kind: str | None = None
    latency_ms: float | None = None  # EWMA over successful calls only
    latency_samples: int = 0
    input_tokens: int = 0
    output_tokens: int = 0


class Telemetry:
    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self.clock = clock
        self._lock = threading.Lock()
        self._models: dict[tuple[str, str], ModelStats] = {}
        self._cooldown: dict[str, float] = {}

    def _stats(self, provider: str, model: str) -> ModelStats:
        key = (provider, model)
        if key not in self._models:
            self._models[key] = ModelStats(provider, model)
        return self._models[key]

    def record_success(
        self,
        provider: str,
        model: str,
        latency_ms: float,
        *,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
    ) -> None:
        with self._lock:
            s = self._stats(provider, model)
            s.calls += 1
            s.successes += 1
            s.consecutive_failures = 0
            s.last_success_at = self.clock()
            lat = max(0.0, float(latency_ms))
            s.latency_ms = lat if s.latency_ms is None else (1 - _EWMA) * s.latency_ms + _EWMA * lat
            s.latency_samples += 1
            s.input_tokens += input_tokens or 0
            s.output_tokens += output_tokens or 0

    def record_failure(
        self, provider: str, model: str, kind: str, *, retry_after: float | None = None
    ) -> None:
        with self._lock:
            s = self._stats(provider, model)
            s.calls += 1
            s.failures += 1
            s.consecutive_failures += 1
            s.last_failure_at = self.clock()
            s.last_error_kind = kind
            if kind == "rate_limit":
                wait = DEFAULT_COOLDOWN_S if retry_after is None else retry_after
                until = self.clock() + min(MAX_COOLDOWN_S, max(0.0, wait))
                self._cooldown[provider] = max(self._cooldown.get(provider, 0.0), until)

    def cooldown_remaining(self, provider: str) -> float | None:
        with self._lock:
            until = self._cooldown.get(provider)
        if until is None:
            return None
        left = until - self.clock()
        return left if left > 0 else None

    def latency(self, model: str) -> float | None:
        with self._lock:
            rows = [s for (_, m), s in self._models.items() if m == model and s.latency_samples]
        if not rows:
            return None
        return min(s.latency_ms for s in rows if s.latency_ms is not None)

    def latencies(self) -> dict[str, float]:
        with self._lock:
            out: dict[str, float] = {}
            for (_, model), s in self._models.items():
                if s.latency_ms is not None:
                    out[model] = min(out.get(model, s.latency_ms), s.latency_ms)
        return out

    def state(self, provider: str, model: str | None = None) -> str:
        if self.cooldown_remaining(provider) is not None:
            return "cooling_down"
        with self._lock:
            rows = [
                s for (p, m), s in self._models.items()
                if p == provider and (model is None or m == model)
            ]
        if not rows or not any(s.calls for s in rows):
            return "unknown"
        if any(s.consecutive_failures >= 3 for s in rows):
            return "failing"
        if any(s.consecutive_failures for s in rows):
            return "degraded"
        return "healthy"

    def snapshot(self) -> list[dict[str, object]]:
        with self._lock:
            rows = [asdict(s) for s in self._models.values()]
        for row in rows:
            row["state"] = self.state(str(row["provider"]), str(row["model"]))
            row["cooldown_remaining_s"] = self.cooldown_remaining(str(row["provider"]))
        return sorted(rows, key=lambda r: (str(r["provider"]), str(r["model"])))

    def reset(self) -> None:
        with self._lock:
            self._models.clear()
            self._cooldown.clear()
