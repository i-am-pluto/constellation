---
name: interface
description: How to work across a link between two applications (HTTP API, queue, topic, event, shared table, library).
---

# Talking between applications

You reach this through a `sends_to` or `receives_from` edge. The other side, what is known about the link and
the **evidence** (`path:line`) are below.

## How to work
1. Find the other side and open the evidence lines with read_code; search_code from there. Do not read a whole repo.
2. Follow one request or message end to end: the same id or time window in both applications' logs.
3. Check the usual breaks: URL or queue name, method and payload shape, auth, timeout, retry, dead letters.
4. Say which side is at fault only with a line of code or a log line from that side.
5. Read only. Sending a request or message that changes anything is the person's decision.
