---
name: alerts
description: How to read alerts and on-call routing (PagerDuty, Opsgenie, Grafana alerting) for an application.
---

# Alerts

You reach this through an `alerts_to` edge. The edge's **connection info** names the service or routing key
and the escalation policy for this application.

## How to work
1. Pull alerts for the window that matters and dedupe by alert id; summarise by severity, service and age.
2. Say who is on call when it helps; link the incident.
3. Correlate with logs and runtime edges of the same application before concluding anything.
4. Acknowledging, resolving or paging is a vendor write: propose it.
