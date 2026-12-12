from typing import Literal

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.core.errors import AppError
from app.services import model_selection
from app.services.ai_gateway import (
    PROVIDERS,
    build_runtime,
    complete_chat,
    model_lists,
    provider_specs,
    provider_status,
    stream_events,
)

router = APIRouter(prefix="/ai")


class MessageIn(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str = Field(min_length=1)


class ChatIn(BaseModel):
    model: str = ""
    messages: list[MessageIn] = Field(min_length=1)
    strategy: Literal[
        "quality",
        "cost",
        "speed",
        "balanced",
        "reasoning",
        "coding",
        "research",
        "multimodal",
        "user",
        "automatic",
    ] = "automatic"
    task: str | None = None
    requires_vision: bool = False


@router.get("/providers")
def list_providers(request: Request) -> dict[str, object]:
    return {"providers": provider_status(request.app.state.settings)}


@router.get("/models")
def list_models(request: Request) -> dict[str, object]:
    registry, _providers = build_runtime(request.app.state.settings)
    models = [
        {
            "model_id": model.model_id,
            "provider": model.provider,
            "capability_source": model.capability_source,
            "supports_streaming": model.supports_streaming,
            "supports_tools": model.supports_tools,
            "supports_vision": model.supports_vision,
            "context_window": model.context_window,
            "price_source": model.price_source,
        }
        for model in registry.list_models()
    ]
    return {"models": models}


class SelectionIn(BaseModel):
    models: list[str] = Field(max_length=model_selection.MAX_MODELS)


def _selection(settings: object) -> dict[str, object]:
    lists = model_lists(settings)  # type: ignore[arg-type]
    keys = {name: (key is not None, required)
            for name, _b, key, _m, required in provider_specs(settings)}  # type: ignore[arg-type]
    return {
        "configurable": bool(getattr(settings, "model_selection_path", None)),
        "max_models": model_selection.MAX_MODELS,
        "providers": [
            {"provider": name, "models": list(lists[name][0]), "source": lists[name][1],
             "credential": ("not_required" if not keys[name][1]
                            else "set" if keys[name][0] else "missing")}
            for name in PROVIDERS
        ],
    }


@router.get("/models/selection")
def get_selection(request: Request) -> dict[str, object]:
    return _selection(request.app.state.settings)


@router.put("/models/selection/{provider}")
def put_selection(provider: str, body: SelectionIn, request: Request) -> dict[str, object]:
    settings = request.app.state.settings
    if provider not in PROVIDERS:
        raise AppError("unknown_provider", f"{provider[:40]} is not a known provider", 404)
    if not settings.model_selection_path:
        raise AppError("model_selection_not_configured",
                       "model selection is off: set THANOS_MODEL_SELECTION_PATH", 409)
    try:
        model_selection.save(settings.model_selection_path, provider, body.models)
    except model_selection.SelectionError as exc:
        raise AppError("invalid_model_selection", str(exc), 422) from exc
    return _selection(settings)


@router.post("/chat")
async def chat(body: ChatIn, request: Request) -> dict[str, object]:
    return await complete_chat(
        request.app.state.settings,
        model=body.model,
        messages=[item.model_dump() for item in body.messages],
        strategy=body.strategy,
        task=body.task,
        requires_vision=body.requires_vision,
        stream=False,
    )


@router.post("/chat/stream")
async def chat_stream(body: ChatIn, request: Request) -> StreamingResponse:
    events = stream_events(
        request.app.state.settings,
        model=body.model,
        messages=[item.model_dump() for item in body.messages],
        strategy=body.strategy,
        task=body.task,
        requires_vision=body.requires_vision,
    )
    return StreamingResponse(events, media_type="text/event-stream")

