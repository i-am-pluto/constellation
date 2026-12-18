---
name: comms
description: How to read conversation context and send messages (Slack, Teams, webhooks) for an application.
---

# Comms

You reach this through a `notifies_via` edge. The edge's **connection info** names the workspace, the
channels for this application (and what each is for), and how to reach people. Never invent channels.

## How to work
1. Read only what the question needs: search the named channels for the time window that matters, then summarise.
   Conversations are private by default; do not paste them into the graph.
2. Sending a message is a vendor write: propose it with the exact text and the target channel or thread.
3. Keep messages short: what happened, why it matters, one link or next step. Reply in the thread if one exists.
4. On rate limits, wait once as told, then report instead of retrying in a loop.
5. Never put secrets or personal data in a message.
