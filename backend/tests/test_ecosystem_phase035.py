import pytest

from ai.ecosystem.registry import (
    MODEL_ROUTER_OWNER,
    Decision,
    EcosystemNotEnabled,
    external_call,
    owners,
    records,
)


def test_nothing_is_installed():
    assert records()
    assert all(row.installed is False for row in records())
    assert not any(row.decision is Decision.SELECTED_FOR_INTEGRATION for row in records())


def test_one_owner_per_capability_and_router_stays_internal():
    owned = owners()
    assert len(owned) == len(set(owned))
    assert "model_routing" not in owned
    assert MODEL_ROUTER_OWNER == "thanos-strategy-router"
    assert owned["orchestration"] == "LangGraph"
    assert owned["browser"] == "Playwright"


def test_blocked_licenses_are_not_owners():
    blocked = {row.name for row in records() if row.decision is Decision.BLOCKED}
    assert {"VectorBT", "NautilusTrader", "Arize Phoenix"} <= blocked
    assert set(owners().values()).isdisjoint(blocked)


def test_external_call_fails_closed():
    with pytest.raises(EcosystemNotEnabled):
        external_call("LangGraph")
