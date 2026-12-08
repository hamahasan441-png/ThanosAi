# Context management

`estimate_tokens` is `ceil(characters / 4)`. It is an estimate, not provider usage.

`fit_messages` drops the oldest non-system messages until the estimate fits. System messages are never dropped. If they alone exceed the budget, it raises `ContextOverflow`.

The chat route does not truncate yet. The helper is ready for a later memory phase and is unit tested.
