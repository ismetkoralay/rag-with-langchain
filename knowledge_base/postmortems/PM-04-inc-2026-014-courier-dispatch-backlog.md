---
doc_id: PM-04
title: "INC-2026-014: courier.assign backlog after courier-dispatch consumers deadlocked"
type: postmortem
incident_id: INC-2026-014
incident_date: 2026-04-03
severity: SEV2
duration_minutes: 94
services: [courier-dispatch, orders-api]
team: delivery
alerts: [RabbitMQQueueBacklogHigh, CourierAssignmentDelayHigh]
related: [RB-09, RB-15, RB-23, RB-24]
---
# INC-2026-014: courier.assign backlog after courier-dispatch consumers deadlocked

## Summary
On Friday 2026-04-03, at the start of the Fresh Friday peak, courier-dispatch stopped assigning couriers. Release 2.9.0, deployed that afternoon, had raised the RabbitMQ prefetch from 20 to 200. Under peak load the consumers deadlocked on a Postgres advisory lock, stopped acknowledging messages, and the `courier.assign` queue grew to a peak of 48,000 ready messages.

No orders were lost, but affected deliveries were delayed 52 minutes on average. The team restored `MQ_PREFETCH=20`, restarted the consumers and rolled back to 2.8.4. The first page came 23 minutes after consumers stopped.

## Impact
- About 7,900 orders waited for a courier; their deliveries were delayed 52 minutes on average.
- Same-day delivery slots were hidden with `ks.delivery.slot_booking` from 16:20 to 17:10.
- `courier.assign` backlog peaked at 48,000 ready messages at 16:38.

## Timeline (UTC)
- 13:20 - Argo CD syncs `courier-dispatch-prod` to 2.9.0, which changes the default `MQ_PREFETCH` from 20 to 200.
- 14:00 - Fresh Friday change freeze starts.
- 15:38 - Ack rate on `courier.assign` drops to near zero; 1,200 messages unacked (6 pods x 200). Impact starts.
- 15:44 - Oldest message passes 5 minutes (no age alert existed).
- 15:58 - Delivery Operations reports idle couriers in `#delivery-ops`.
- 16:01 - RabbitMQQueueBacklogHigh fires (ready messages > 10,000) and pages `delivery-primary`.
- 16:04 - On-call acknowledges. CourierAssignmentDelayHigh fires.
- 16:07 - SEV2 declared with `/incident new`; channel `#inc-20260403-courier-backlog`. IC joins from `incident-commanders`.
- 16:12 - courier-dispatch restarted. Acks resume for about 3 minutes, then stop again.
- 16:20 - With the Delivery Ops lead, the IC turns on `ks.delivery.slot_booking`.
- 16:24 - `pg_locks` on `orders-db` shows over 140 ungranted advisory locks; DB pool 25 of 25 on every pod.
- 16:31 - IC approves a freeze exception. Auto-sync disabled; `kubectl -n delivery set env deployment/courier-dispatch MQ_PREFETCH=20`.
- 16:38 - Consumers acknowledge steadily. Backlog peaks at 48,000.
- 16:41 - courier-dispatch scaled from 6 to 12 replicas to drain the queue.
- 16:52 - `argocd app rollback courier-dispatch-prod` to 2.8.4.
- 17:10 - `ks.delivery.slot_booking` turned off.
- 17:12 - Backlog drained; p90 assignment delay under 4 minutes. Incident mitigated.

## Root cause
courier-dispatch handles each delivered message in its own goroutine, so the prefetch value is also its concurrency. Each handler opens a transaction, takes `pg_advisory_xact_lock(zone_id)` to serialize assignments per delivery zone, and then loads courier availability through a second connection from the same pool, which has 25 connections per pod. With a prefetch of 20 there were always free connections for that second step. With 200, busy Fresh Friday zones filled all 25 connections with handlers waiting for the zone lock, while the handler that held the lock waited for a connection that never came free. Postgres could not detect this deadlock because half of the wait was inside the application's connection pool, and pool acquisition had no timeout.

The change looked safe in staging, where the load test spread orders evenly across 20 zones and never produced lock contention. The backlog also grew faster than the order rate: orders-api re-publishes an `order.awaiting_courier` reminder every 5 minutes for each unassigned order, so every minute of stall added more messages.

## Detection
Detection was slow. The only queue alert at the time was ready messages above 10,000, which took 23 minutes to cross. The oldest message was already 5 minutes old at 15:44, 6 minutes after the stall started. Delivery Operations noticed before any alert fired.

## Resolution and recovery
The first restart cleared the deadlock for only a few minutes, which pointed to configuration rather than load. After the lock evidence at 16:24 the team set `MQ_PREFETCH=20`, scaled to 12 replicas to drain the backlog, and rolled back to 2.8.4.

## What went well
- Quorum queues held the backlog; no messages were lost.
- Delivery Operations escalated early and helped decide to hide same-day slots.

## What went poorly
- The alert relied only on queue depth, so a full stop at moderate traffic stayed silent for 23 minutes.
- A concurrency change shipped on a Friday afternoon, just before the peak and the freeze.
- No load test covered zone contention.

## Action items
| ID | Action | Owner | Due | Status |
|---|---|---|---|---|
| REL-270 | Add oldest message age > 5m to RabbitMQQueueBacklogHigh | Delivery | 2026-04-17 | Done |
| REL-271 | Load test queue consumers with a Fresh Friday zone profile | Delivery | 2026-05-29 | Done |
| REL-272 | Reuse the transaction connection for availability lookups; 2 s pool acquire timeout | Delivery | 2026-04-24 | Done |

## Lessons learned
Queue depth tells you how much work is waiting, not whether work is moving. A consumer that has stopped completely can hide behind a modest backlog for a long time, while the age of the oldest message shows the problem within minutes. We also learned that prefetch is not just a tuning knob: for a consumer that processes messages in parallel, it sets how much concurrency hits the database and its locks. Changes to it need production-like load tests and should never ship right before a peak.
