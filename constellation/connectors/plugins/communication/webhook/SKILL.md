# Webhook (communication subtype, generic JSON POST)

Fallback for tools with an incoming-webhook URL. Guidance, not a fence: use `raw` for any JSON body.

- Auth: the webhook URL is the secret; it sits in the env var named by `endpoint_ref`. Must be https. Never log or echo it.
- `verify()` makes no network call (a POST would deliver a message); it checks the env var and https only.
- `send(scope, message, thread=None)` POSTs `{"text": message}`; `thread` adds `"thread"`. Edge `scope.payload` (dict) is merged into the body, `scope.headers` adds non-secret headers.
- `read` is unsupported (raises `NotImplementedError`).
- `raw({"json": <body>, "headers": {...}})` POSTs exactly that body, for receivers expecting another schema (e.g. blocks or cards).
- Errors: HTTP >= 400 raises `WebhookError` with the status only. Receivers often return 200 with a text body; the response is returned as `{status, response}`.
- Pitfalls: schemas differ per receiver (some want `content`, not `text`: set it via `scope.payload`/`raw`); no delivery receipt; no retries here.
