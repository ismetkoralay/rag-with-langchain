---
doc_id: RB-27
title: Postmortem process
type: runbook
services: []
team: platform
alerts: []
related: [RB-26, PM-01, PM-09, PM-11]
last_reviewed: 2026-10-20
---
# Postmortem process

## Overview
A postmortem is the written record of an incident: what happened, why it happened, and what we change so it does not happen again. Brightcart postmortems are **blameless**. They describe systems, signals and decisions, not who made a mistake. Published postmortems are at `https://runbooks.bc.internal/PM-<nn>`.

## When to use
- **Required** for every SEV1 and SEV2 incident (severities are defined in RB-26).
- Optional for SEV3 and SEV4. Write one when the IC or an engineering manager asks, or when the incident exposed a gap worth tracking. INC-2026-040 (SEV3, duplicate SMS) is an example.

## Impact
Postmortems are how reliability work gets prioritised. Every action item becomes a Jira ticket in the `REL` project, and open REL tickets are reviewed every week. For example, REL-202 (page when a certificate expires in less than 3 days) came from INC-2026-003, and REL-345 (`lock_timeout = 5s` for migrations) came from INC-2026-033. Without a postmortem, the same gap tends to cause the next incident.

## Diagnosis
Collect the facts before writing:
1. Before the incident channel is archived, the IC names a postmortem owner, usually the Ops Lead from the team that owns the failing service.
2. Gather the Scribe's timeline from the incident channel, PagerDuty alert and acknowledgement times, Grafana panels (with the UTC time range visible), `argocd app history` for deploys, and the Unleash event log for kill switch toggles.
3. Quantify impact in customer terms: failed checkouts, affected users, delayed orders, minutes of impact and SLO error budget used.

## Mitigation
Write, review and close:
1. Write the draft **within 3 business days** of the incident being resolved, using the postmortem template. Front matter: `doc_id`, `title`, `type`, `incident_id`, `incident_date`, `severity`, `duration_minutes`, `services`, `team`, `alerts`, `related`. Sections, in this order: Summary, Impact, Timeline (UTC), Root cause, Detection, Resolution and recovery, What went well, What went poorly, Action items, Lessons learned.
2. Keep it blameless:
   - Name roles, not people ("the on-call engineer", "the IC").
   - Explain why each decision made sense with the information available at the time.
   - Ask "why did the system allow this?" rather than "who did this?".
3. Create each action item as a Jira ticket in project `REL` and list it in the Action items table: `ID | Action | Owner | Due | Status`. The owner is a team, the due date is a real date, and each action is specific enough to be closed.
4. Share the draft in `#incidents` at least one business day before the review.
5. Present it at the **Tuesday Incident Review** (every Tuesday, 15:00-16:00 UTC). The owner walks through the timeline and root cause; the review agrees on the root cause and the action items, and the draft becomes final.
6. Publish it and add it to the Related section of the runbooks involved.

## Escalation
- Draft not ready after 3 business days: the IC tells the owning team's engineering manager, and the incident goes on the next Tuesday Incident Review agenda anyway.
- No agreement on the root cause or the action items: the engineering managers of the teams involved decide in the review.
- Open REL tickets past their due date are listed at the start of every Tuesday Incident Review.

## Related
- RB-26 Incident response and severity levels
- PM-01 INC-2026-003, PM-09 INC-2026-033, PM-11 INC-2026-040
