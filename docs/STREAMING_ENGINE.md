# Streaming

`POST /api/v1/ai/chat/stream` returns `text/event-stream` after the same checks as chat.

Events:

- `routing.completed`
- `response.delta`
- `response.completed`
- `response.failed`

The route returns HTTP 409 `streaming_not_declared` when the selected model does not have streaming declared. It does not emit timed fake deltas.

The Android client does not consume this stream yet. The catalog interface only lists models and providers.
