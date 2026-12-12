"""The owner chooses each provider's models; a key alone is enough to discover them.

On the phone only keys reach the backend, never a ``THANOS_*_MODELS`` list, so
before this change no model was ever registered there.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_infinity_m12_api import AI, KEY, LOCAL, _app, mocked_anthropic  # noqa: F401

from app.config.settings import Settings
from app.services import model_selection
from app.services.ai_gateway import build_runtime, model_lists

SEL = "/api/v1/ai/models/selection"


def test_the_store_validates_and_writes_atomically(tmp_path: Path) -> None:
    path = str(tmp_path / "state" / "models.json")
    assert model_selection.load(path) == {}
    assert model_selection.save(path, "gemini", [" gemini-2.5-flash ", "gemini-2.5-flash",
                                                 "models/gemini-2.5-pro"]) == (
        "gemini-2.5-flash", "models/gemini-2.5-pro")
    assert model_selection.load(path) == {"gemini": ("gemini-2.5-flash", "models/gemini-2.5-pro")}
    for bad in (["has space"], ["x" * 101], [""], ["a;rm -rf"], [f"m{i}" for i in range(21)]):
        with pytest.raises(model_selection.SelectionError):
            model_selection.save(path, "gemini", bad)
    assert model_selection.save(path, "gemini", []) == ()
    assert model_selection.load(path) == {}
    assert [p.name for p in (tmp_path / "state").iterdir()] == ["models.json"]
    with pytest.raises(model_selection.SelectionError):
        model_selection.save(None, "gemini", ["a"])
    # A hand-edited file: an invalid list is dropped, the rest kept.
    Path(path).write_text(json.dumps({"providers": {"xai": ["grok-4"], "openai": ["bad id"],
                                                    "anthropic": "not-a-list"}}))
    assert model_selection.load(path) == {"xai": ("grok-4",)}
    Path(path).write_text("{not json")
    assert model_selection.load(path) == {}


def test_a_choice_replaces_the_settings_list_and_a_key_alone_registers_nothing(
        tmp_path: Path) -> None:
    path = str(tmp_path / "models.json")
    s = Settings(anthropic_api_key=KEY, gemini_api_key="g-key", gemini_models="gemini-old",
                 model_selection_path=path)
    registry, providers = build_runtime(s)
    assert {m.model_id for m in registry.list_models()} == {"gemini-old"}
    assert set(providers) == {"gemini"}
    # Discovery sees the keyed provider, but nothing routes to it.
    registry, providers = build_runtime(s, include_unlisted=True)
    assert {"anthropic", "gemini"} <= set(providers)
    assert {m.provider for m in registry.list_models()} == {"gemini"}
    model_selection.save(path, "anthropic", ["claude-test"])
    model_selection.save(path, "gemini", ["gemini-new"])
    registry, providers = build_runtime(s)
    assert {(m.provider, m.model_id) for m in registry.list_models()} == {
        ("anthropic", "claude-test"), ("gemini", "gemini-new")}
    lists = model_lists(s)
    assert lists["gemini"] == (("gemini-new",), "selection")
    assert lists["xai"] == ((), None)
    # A choice without the provider's key registers nothing.
    model_selection.save(path, "xai", ["grok-4"])
    assert "xai" not in build_runtime(s)[1]


def test_choose_discover_and_route_through_the_api(tmp_path: Path, mocked_anthropic) -> None:  # noqa: F811
    app = _app(tmp_path, anthropic_api_key=KEY,
               model_selection_path=str(tmp_path / "state" / "models.json"))
    c = TestClient(app, client=LOCAL)
    rows = {p["id"]: p for p in c.get(f"{AI}/providers").json()["providers"]}
    a = rows["anthropic"]
    assert a["status"] == "not_configured" and a["credential"] == "set"
    assert a["discoverable"] is True and a["blocker"] == "choose its models (Discover, then Use)"
    assert rows["gemini"]["credential"] == "missing"
    assert rows["gemini"]["blocker"] == "add its API key"
    assert rows["openai"]["blocker"] == "set THANOS_OPENAI_BASE_URL"
    assert rows["ollama"]["credential"] == "not_required"
    # A key is enough to list the provider's models.
    disc = c.post(f"{AI}/discovery", json={"provider": "anthropic"})
    assert disc.status_code == 200, disc.text
    assert {m["model_id"]: m["registered"] for m in disc.json()["models"]} == {
        "claude-test": False, "claude-new": False}
    assert "PUT /ai/models/selection" in disc.json()["note"]
    assert c.post("/api/v1/ai/chat", json={"messages": [{"role": "user", "content": "hi"}]}
                  ).json()["error"]["code"] == "provider_not_configured"

    sel = c.get(SEL).json()
    assert sel["configurable"] is True and sel["max_models"] == 20
    assert {p["provider"]: p["source"] for p in sel["providers"]}["anthropic"] is None
    put = c.put(f"{SEL}/anthropic", json={"models": ["claude-test", "claude-new"]})
    assert put.status_code == 200, put.text
    row = {p["provider"]: p for p in put.json()["providers"]}["anthropic"]
    assert row == {"provider": "anthropic", "models": ["claude-test", "claude-new"],
                   "source": "selection", "credential": "set"}
    assert KEY not in put.text and KEY not in c.get(SEL).text
    st = {p["id"]: p for p in c.get(f"{AI}/providers").json()["providers"]}["anthropic"]
    assert st["status"] == "configured_not_live_tested" and st["model_source"] == "selection"
    assert sorted(m["model_id"] for m in st["models"]) == ["claude-new", "claude-test"]
    chat = c.post("/api/v1/ai/chat", json={"model": "claude-test",
                                           "messages": [{"role": "user", "content": "ready?"}]})
    assert chat.status_code == 200, chat.text
    assert mocked_anthropic[-1]["model"] == "claude-test"

    assert c.put(f"{SEL}/anthropic", json={"models": ["bad id"]}).status_code == 422
    assert c.put(f"{SEL}/nobody", json={"models": ["x"]}).json()["error"]["code"] == \
        "unknown_provider"
    assert c.put(f"{SEL}/anthropic", json={"models": [f"m{i}" for i in range(21)]}
                 ).status_code == 422
    # Clearing the choice brings back the settings list (empty here).
    assert c.put(f"{SEL}/anthropic", json={"models": []}).status_code == 200
    assert c.get("/api/v1/ai/models").json()["models"] == []


def test_without_a_path_the_choice_is_refused(tmp_path: Path) -> None:
    c = TestClient(_app(tmp_path), client=LOCAL)
    assert c.get(SEL).json()["configurable"] is False
    r = c.put(f"{SEL}/gemini", json={"models": ["gemini-2.5-flash"]})
    assert r.status_code == 409 and r.json()["error"]["code"] == "model_selection_not_configured"


def test_the_phone_can_choose_models_and_use_openai(tmp_path: Path) -> None:
    from app.embedded import build_settings

    s = build_settings(tmp_path, {"openai_api_key": "sk-test-0000000000000000"})
    assert s.model_selection_path and s.openai_base_url == "https://api.openai.com/v1"
    assert build_runtime(s)[1] == {}
    assert "openai" in build_runtime(s, include_unlisted=True)[1]
    model_selection.save(s.model_selection_path, "openai", ["gpt-test"])
    assert [m.model_id for m in build_runtime(s)[0].list_models()] == ["gpt-test"]


def test_the_selection_routes_follow_the_policy() -> None:
    from app.security.rbac import ROLES
    from app.security.route_policy import POLICY

    assert len(POLICY) >= 402  # M24 400 + the two selection routes; M25 adds 7 and holds the count
    put = POLICY[("PUT", "/ai/models/selection/{provider}")]
    assert (put.auth, put.permission, put.mutation, put.audit) == (
        "authenticated", "agents:configure", "write", True)
    assert "agents:configure" not in ROLES["researcher"] | ROLES["observer"]
    assert POLICY[("GET", "/ai/models/selection")].permission == "system:read"
