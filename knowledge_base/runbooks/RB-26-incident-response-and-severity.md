---
doc_id: RB-26
title: Incident response and severity levels
type: runbook
services: []
team: platform
alerts: []
related: [RB-27, RB-23, RB-24]
last_reviewed: 2026-10-19
---
# Incident response and severity levels

## Overview
How Brightcart declares, runs and closes production incidents. It applies to every team and every service. All times are UTC.

## When to use
- Any page where customers are, or may be, affected.
- Customer Support reports a problem that monitoring missed (as in INC-2026-029).
- You are unsure whether it is an incident. Declare it: closing or downgrading an incident is cheap.

## Impact
Severity is set by customer impact, not by cause:

| Severity | Criteria | Incident Commander | Status page | Slack |
|---|---|---|---|---|
| SEV1 | Checkout unavailable; or card auth success < 80% for > 5 min; or data loss or security breach | Mandatory | Within 15 min | `#incidents` and `#exec-incidents` |
| SEV2 | Major feature degraded (search down, delivery slots missing, card auth success 80-95%); or SLO burn rate > 10x for 1 h | Mandatory | Within 30 min | `#incidents` |
| SEV3 | Minor degradation with a workaround | Not required; the owning team handles it | Optional | `#incidents` |
| SEV4 | No customer impact | Not required | No | Team channel |

Status page deadlines count from the moment the incident is declared. Anyone in the incident channel may raise the severity; only the IC lowers it.

## Diagnosis
1. Acknowledge the page within 5 minutes.
2. Check impact on the service dashboards in Grafana (`grafana.bc.internal`) and pick a severity from the table. If you are torn between two levels, pick the higher one.
3. Run `/incident new` in Slack. Incident Bot asks for a severity and a short name, creates the channel `#inc-<yyyymmdd>-<short-name>` (for example `#inc-20260811-orders-table-lock`) and announces it in `#incidents`.
4. For SEV1 and SEV2, run `/incident page-ic` to page the `incident-commanders` rotation. Until the IC joins, the first responder acts as IC.

## Mitigation
Roles for SEV1 and SEV2:
- **Incident Commander (IC)**: owns decisions and the severity, coordinates teams, and does not run commands. During the Fresh Friday freeze (Fridays 14:00-20:00 UTC) only fixes approved by the IC may ship.
- **Ops Lead**: usually the owning team's on-call; investigates and carries out mitigations.
- **Comms Lead**: updates the status page `status.brightcart.example` at least every 30 minutes, posts in `#incidents` (and for SEV1 in `#exec-incidents`), and keeps Customer Support informed.
- **Scribe**: keeps the timeline in the incident channel, with UTC timestamps for every command, kill switch toggle and decision.

Working rules:
- Mitigate first; find the root cause later.
- Rollback before roll-forward: in a SEV1 or SEV2, if a recent deploy may be the cause, roll it back (RB-23). If a kill switch covers the failing path, use it (RB-24).
- Announce every production change in the incident channel before making it.
- The IC closes the incident with `/incident resolve` once metrics are back to normal, and the Comms Lead posts the final "Resolved" update on the status page.

## Escalation
Paging (PagerDuty, all rotations):
- Acknowledge within 5 minutes.
- Not acknowledged after 10 minutes: auto-escalates to the secondary on-call.
- Not acknowledged after 20 minutes: escalates to the engineering manager on call.

To pull in another team, page its rotation, for example `data-primary` for RDS, Redis, RabbitMQ and OpenSearch, or `platform-primary` for Kubernetes, Prometheus, DNS and certificates. Every SEV1 and SEV2 requires a postmortem (RB-27).

## Related
- RB-27 Postmortem process
- RB-23 Rolling back a deployment with Argo CD
- RB-24 Using kill switches (Unleash)
