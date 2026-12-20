---
doc_id: PM-05
title: "INC-2026-018: Paid orders shown as pending after payments-db-ro lag reached 14 minutes"
type: postmortem
incident_id: INC-2026-018
incident_date: 2026-05-12
severity: SEV2
duration_minutes: 71
services: [payments-api, payments-db]
team: data
alerts: [PostgresReplicationLagHigh]
related: [RB-06, RB-07, RB-26]
---
# INC-2026-018: Paid orders shown as pending after payments-db-ro lag reached 14 minutes

## Summary
On Tuesday 2026-05-12, from 09:09 to 10:20 UTC, the read replica `payments-db-ro` stopped applying changes from `payments-db`. payments-api reads order status from this replica, so customers who had just paid saw their order as "payment pending". Replication lag peaked at 14 minutes.

The replica was not broken. It was waiting for a 40-minute `finance-recon` export query to finish, because the replica parameter `max_standby_streaming_delay` was set to `-1`, so PostgreSQL waited for conflicting queries forever instead of cancelling them. We cancelled the export with `pg_cancel_backend`, but it retried itself and blocked replay again. The lasting fix was to set `max_standby_streaming_delay = 30s` and move finance exports to a new, dedicated replica, `payments-db-analytics`.

## Impact
- 71 minutes in which recently paid orders could show "payment pending".
- About 1,950 customer contacts, mostly "I was charged but my order says pending".
- About 230 customers started a second payment. Our idempotency check on the order id blocked the duplicate charges; no customer was charged twice.
- Card authorisations and order creation were not affected; they use the primary.

## Timeline (UTC)
- 09:04 - The daily `finance-recon` export starts on `payments-db-ro` as role `finance_recon` (normal runtime about 40 minutes).
- 09:09 - Autovacuum on the primary cleans `payment_transactions`. Replaying that WAL conflicts with the export's snapshot; with `max_standby_streaming_delay = -1`, replay stops.
- 09:14 - PostgresReplicationLagHigh (lag > 30 s for 5m) pages `data-primary`.
- 09:17 - On-call acks. Replica CPU, IOPS and network look normal; `pg_stat_activity` on the primary shows nothing unusual.
- 09:20 - Customer Support reports a jump in "payment pending" contacts in `#incidents`.
- 09:21 - SEV2 declared with `/incident new`; channel `#inc-20260512-replica-lag`. `payments-primary` joins.
- 09:23 - The Payments on-call runs `pg_stat_activity` on the replica, finds the export (transaction age 19 minutes) and cancels it with `pg_cancel_backend`. Lag peaked at 14 minutes.
- 09:27 - Replica caught up. Order statuses correct again.
- 09:33 - The export's scheduler retries the failed run automatically. Replay blocks again at 09:36.
- 09:38 - Status page updated: "Some paid orders may temporarily show as pending. You have not been charged twice."
- 09:41 - PostgresReplicationLagHigh fires again. Second `pg_cancel_backend`; lag reached 5 minutes. Finance disables the job's retries.
- 09:52 - `data-primary` sets `max_standby_streaming_delay` to 30 s in parameter group `payments-db-ro-pg16` (dynamic, no reboot).
- 09:56 - Replica caught up.
- 10:20 - No new "payment pending" contacts for 20 minutes. Incident resolved.

## Root cause
`payments-db-ro` served two very different workloads: short customer-facing order-status reads and long finance exports. In 2025 the finance team asked for their reports to stop being cancelled with "canceling statement due to conflict with recovery", and `max_standby_streaming_delay` was set to `-1` on the replica. That made the export run reliably, but it also meant that any query holding an old snapshot could stop WAL replay for as long as it ran. On 12 May the reconciliation was larger than usual and overlapped with heavy autovacuum on `payment_transactions`, and customers noticed for the first time.

Two things made it longer. First, the responder looked for network or I/O problems and checked the primary, not the replica. RB-06 did not mention standby conflicts at the time. Second, the export's scheduler retried on any failure, so cancelling the query brought it straight back.

## Detection
PostgresReplicationLagHigh fired 5 minutes after replay stopped, as intended. Customer Support reported the impact 6 minutes later.

## Resolution and recovery
We cancelled the export twice, disabled its retries, and set `max_standby_streaming_delay` to 30 s so that a conflicting query is cancelled after 30 seconds instead of blocking replay. The next day we created `payments-db-analytics`, a separate replica for finance, and moved the `finance-recon` export there.

## What went well
- The idempotency check prevented double charges.
- The status page message reduced contacts in the second half of the incident.

## What went poorly
- Time spent on the primary instead of the replica.
- The export retried automatically and caused a second stall.
- A setting that traded customer freshness for report reliability had been made without a review.

## Action items
| ID | Action | Owner | Due | Status |
|---|---|---|---|---|
| REL-288 | Set `max_standby_streaming_delay = 30s` on all customer-facing replicas, add a parameter-group drift check, update RB-06 with standby-conflict diagnosis | Data team | 2026-05-26 | Done |
| REL-289 | Create replica `payments-db-analytics` and move all finance exports to it; revoke `finance_recon` on `payments-db-ro` | Data team | 2026-05-29 | Done |

## Lessons learned
A read replica is not a free place to run anything read-only. Every replica must choose between applying changes on time and letting long queries finish, and one setting decides. We had made that choice for the finance report and forgotten that customers were reading from the same replica. Workloads with different freshness needs now get different replicas, and the replica that customers read from always prefers replay. When replication lag pages, look at what is running on the replica first.
