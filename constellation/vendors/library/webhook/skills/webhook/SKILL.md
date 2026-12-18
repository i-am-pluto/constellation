---
name: webhook
description: Using the webhook tools (webhook_send, webhook_post); both deliver messages, so they are proposed, never called directly.
---

# Webhook tools

Write-only: there is nothing to read. Both tools deliver a message, so propose them with
`propose_vendor_action`, with the exact text, and let the person accept.

- `webhook_send(text, thread?, payload?)` posts `{"text": ...}` merged with `payload` (for example a
  channel override the connection info names).
- `webhook_post(body)` posts any JSON body (for example Slack blocks).
- The URL is the secret; it is never shown. `webhook_check()` only checks it is set and https.
