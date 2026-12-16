"""Point-in-time fundamental and macro observations (master prompt 3F).

Every observation must carry its source, publication timestamp, relevant
market and data availability timestamp. A consumer may use a value only when
``available_at <= decision_time``: ``published_at`` alone is not enough,
because a vendor may publish later or revise a series. No value is ever
filled in, inferred from prices or used before it was available.
"""

from __future__ import annotations

import math
from typing import Any

VALUE_TYPES = ("actual", "consensus", "previous", "revised")
FIELDS = (
    "id",
    "indicator",
    "market",
    "value",
    "unit",
    "period",
    "published_at",
    "available_at",
    "source",
    "value_type",
    "revision_of",
    "notes",
)
REQUIRED = (
    "indicator", "market", "value", "unit", "period", "published_at", "available_at", "source"
)
RULE = (
    "usable only when available_at <= decision_time; published_at alone is not "
    "enough, and a later revision does not change what was available earlier"
)


class FundamentalError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _number(value: Any, name: str, *, positive: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise FundamentalError("invalid_observation", f"{name} must be a number")
    out = float(value)
    if not math.isfinite(out):
        raise FundamentalError("invalid_observation", f"{name} must be finite")
    if positive and out <= 0:
        raise FundamentalError("invalid_observation", f"{name} must be positive")
    return out


def _text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise FundamentalError("invalid_observation", f"{name} must be a non-empty string")
    return value.strip()


def _source(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise FundamentalError("invalid_observation", "source must be an object")
    unknown = set(raw) - {"name", "url", "citation", "primary"}
    if unknown:
        raise FundamentalError("invalid_observation", f"unknown source fields: {sorted(unknown)}")
    name = _text(raw.get("name"), "source.name")
    url = raw.get("url")
    citation = raw.get("citation")
    if url is not None:
        url = _text(url, "source.url")
        if not url.startswith(("https://", "http://")):
            raise FundamentalError("invalid_observation", "source.url must start with http(s)://")
    if citation is not None:
        citation = _text(citation, "source.citation")
    if not url and not citation:
        raise FundamentalError(
            "source_required", "source needs a url or a citation so the observation is traceable"
        )
    primary = raw.get("primary", False)
    if not isinstance(primary, bool):
        raise FundamentalError("invalid_observation", "source.primary must be a boolean")
    out: dict[str, Any] = {"name": name, "primary": primary}
    if url:
        out["url"] = url
    if citation:
        out["citation"] = citation
    return out


def validate_observation(raw: Any) -> dict[str, Any]:
    """Validate and normalise one fundamental observation.

    Raises ``FundamentalError`` with a machine-readable code. Unknown fields
    are refused so a typo cannot silently drop a required timestamp.
    """
    if not isinstance(raw, dict):
        raise FundamentalError("invalid_observation", "an observation must be an object")
    unknown = set(raw) - set(FIELDS)
    if unknown:
        raise FundamentalError("invalid_observation", f"unknown fields: {sorted(unknown)}")
    missing = [k for k in REQUIRED if raw.get(k) is None]
    if missing:
        raise FundamentalError("missing_fields", f"missing required fields: {missing}")
    published = _number(raw["published_at"], "published_at")
    available = _number(raw["available_at"], "available_at")
    if available < published:
        raise FundamentalError(
            "available_before_published",
            "available_at cannot be earlier than published_at",
        )
    value_type = str(raw.get("value_type") or "actual").lower()
    if value_type not in VALUE_TYPES:
        raise FundamentalError(
            "invalid_observation", f"value_type must be one of {list(VALUE_TYPES)}"
        )
    out: dict[str, Any] = {
        "indicator": _text(raw["indicator"], "indicator"),
        "market": _text(raw["market"], "market"),
        "value": _number(raw["value"], "value"),
        "unit": _text(raw["unit"], "unit"),
        "period": _text(raw["period"], "period"),
        "published_at": published,
        "available_at": available,
        "source": _source(raw["source"]),
        "value_type": value_type,
    }
    if raw.get("id") is not None:
        out["id"] = _text(raw["id"], "id")
    if raw.get("revision_of") is not None:
        out["revision_of"] = _text(raw["revision_of"], "revision_of")
    if raw.get("notes") is not None:
        out["notes"] = _text(raw["notes"], "notes")
    return out


def is_available(observation: dict[str, Any], decision_time: float) -> bool:
    """True only when the observation was available at ``decision_time``."""
    t = _number(decision_time, "decision_time")
    return float(observation["available_at"]) <= t


def point_in_time(
    observations: list[dict[str, Any]],
    decision_time: float,
) -> dict[str, Any]:
    """Split observations into usable and excluded at ``decision_time``.

    Invalid observations are reported, never used. Observations whose
    ``available_at`` is after the decision time are excluded even when
    ``published_at`` is before it.
    """
    t = _number(decision_time, "decision_time")
    available: list[dict[str, Any]] = []
    not_yet: list[dict[str, Any]] = []
    invalid: list[dict[str, Any]] = []
    for index, raw in enumerate(observations):
        try:
            obs = validate_observation(raw)
        except FundamentalError as exc:
            invalid.append({"index": index, "code": exc.code, "error": exc.message})
            continue
        if obs["available_at"] <= t:
            available.append(obs)
        else:
            not_yet.append(
                {
                    "index": index,
                    "indicator": obs["indicator"],
                    "market": obs["market"],
                    "published_at": obs["published_at"],
                    "available_at": obs["available_at"],
                    "reason": "available_at is after decision_time",
                }
            )
    return {
        "schema": "thanos.fundamentals_point_in_time.v1",
        "decision_time": t,
        "rule": RULE,
        "available": available,
        "excluded_not_yet_available": not_yet,
        "invalid": invalid,
        "counts": {
            "available": len(available),
            "excluded_not_yet_available": len(not_yet),
            "invalid": len(invalid),
        },
    }
