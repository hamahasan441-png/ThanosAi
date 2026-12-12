"""The models the owner chose for each provider (Providers screen).

A provider's chosen list replaces its ``THANOS_<PROVIDER>_MODELS`` list; a
provider with no choice keeps the settings list. The store holds model ids
only, never a key. It is one small JSON file written atomically; an entry
that does not validate on reading is dropped, not trusted.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from pathlib import Path

MODEL_ID = re.compile(r"^[A-Za-z0-9._:/@+-]{1,100}$")
MAX_MODELS = 20
_LOCK = threading.Lock()
_CACHE: dict[str, tuple[int, dict[str, tuple[str, ...]]]] = {}


class SelectionError(ValueError):
    pass


def clean_models(models: list[str]) -> tuple[str, ...]:
    out: list[str] = []
    for raw in models:
        if not isinstance(raw, str) or not MODEL_ID.fullmatch(raw.strip()):
            raise SelectionError(
                "a model id is 1-100 characters of letters, digits and . _ : / @ + -")
        mid = raw.strip()
        if mid not in out:
            out.append(mid)
    if len(out) > MAX_MODELS:
        raise SelectionError(f"at most {MAX_MODELS} models per provider")
    return tuple(out)


def _parse(path: str) -> dict[str, tuple[str, ...]]:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    providers = raw.get("providers") if isinstance(raw, dict) else None
    out: dict[str, tuple[str, ...]] = {}
    if isinstance(providers, dict):
        for name, models in providers.items():
            if not isinstance(name, str) or not isinstance(models, list):
                continue
            try:
                ids = clean_models(models)
            except SelectionError:
                continue
            if ids:
                out[name] = ids
    return out


def load(path: str | None) -> dict[str, tuple[str, ...]]:
    """Provider -> chosen model ids. Empty when no path is set or no file exists."""
    if not path:
        return {}
    try:
        mtime = os.stat(path).st_mtime_ns
    except OSError:
        return {}
    with _LOCK:
        hit = _CACHE.get(path)
        if hit is None or hit[0] != mtime:
            hit = (mtime, _parse(path))
            _CACHE[path] = hit
        return dict(hit[1])


def save(path: str | None, provider: str, models: list[str]) -> tuple[str, ...]:
    """Replace one provider's list. An empty list removes the choice, so the
    settings list applies again."""
    if not path:
        raise SelectionError("model selection is not configured (THANOS_MODEL_SELECTION_PATH)")
    ids = clean_models(models)
    with _LOCK:
        current = {k: list(v) for k, v in _parse(path).items()}
        if ids:
            current[provider] = list(ids)
        else:
            current.pop(provider, None)
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".models-", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump({"version": 1, "providers": current}, fh, sort_keys=True)
            os.replace(tmp, target)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
        _CACHE.pop(path, None)
    return ids
