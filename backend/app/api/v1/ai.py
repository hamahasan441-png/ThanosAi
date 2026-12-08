from collections.abc import AsyncIterator
from typing import Literal

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.services.ai_gateway import build_runtime, complete_chat, provider_status, stream_events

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
    settings = request.app.state.settings

    async def events() -> AsyncIterator[bytes]:
        async for event in stream_events(
            settings,
            model=body.model,
            messages=[item.model_dump() for item in body.messages],
            strategy=body.strategy,
            task=body.task,
            requires_vision=body.requires_vision,
        ):
            yield event

    return StreamingResponse(events(), media_type="text/event-stream")

