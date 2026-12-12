"""M27: the research focus as the API enforces it.

The focus lives in the quant store. Without a quant runtime there is no focus,
and every check passes, as before M27.
"""

from __future__ import annotations

from typing import Any

from app.core.errors import AppError
from research.discovery.datasets import DatasetError
from research.quant import focus as qf


def targets(state: Any) -> list[dict[str, str]]:
    rt = getattr(state, "quant", None)
    if rt is None:
        return []
    current = rt.store.focus()
    return list(current["targets"]) if current else []


def dataset_items(datasets: Any, refs: list[str]) -> list[tuple[str, str]]:
    """``(instrument, timeframe)`` of each ``dataset_id@version`` reference."""
    items = []
    for ref in refs:
        dataset_id, _, version = ref.partition("@")
        try:
            m = datasets.get(dataset_id, version).manifest
        except DatasetError:
            continue  # the route's own lookup reports unknown datasets
        items.append((str(m["instrument"]), str(m["timeframe"])))
    return items


def require(state: Any, items: list[tuple[str, str]], what: str) -> None:
    try:
        qf.require(targets(state), items, what)
    except qf.FocusError as exc:
        raise AppError(exc.code, str(exc), exc.status_code, exc.details) from exc
