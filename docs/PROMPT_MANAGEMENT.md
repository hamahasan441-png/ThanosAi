# Prompt management

`PromptStore` keeps id and version. `render` fills `{variables}` and fails if one is missing.

`wrap_untrusted` surrounds retrieved text with `<untrusted_content>` markers and strips any nested markers. A template is not allowed to contain those markers itself.

The chat route does not apply a hidden system prompt. Callers send the messages they want.
