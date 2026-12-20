---
doc_id: PM-09
title: "INC-2026-033: Checkout outage caused by a Flyway migration locking the orders table"
type: postmortem
incident_id: INC-2026-033
incident_date: 2026-08-11
severity: SEV1
duration_minutes: 33
services: [orders-api, checkout-api]
team: orders
alerts: [CheckoutApiHighErrorRate]
related: [RB-25, RB-23, RB-26, RB-01]
---
# INC-2026-033: Checkout outage caused by a Flyway migration locking the orders table

## Summary
On Tuesday 2026-08-11, between 17:04 and 17:37 UTC, customers could not place orders. orders-api release 4.26.0 shipped Flyway migration V212, which created an index on `orders(customer_id, created_at)` with a plain `CREATE INDEX`. PostgreSQL locked the `orders` table against writes for as long as the build ran, so checkout failed for 33 minutes. The incident was declared SEV1 because checkout was unavailable. Writes recovered after the Job `orders-db-migrate` was stopped and its database session was ended with `pg_terminate_backend`.

## Impact
- ~9,800 failed checkout attempts. Browsing worked; placing an order failed.
- Payment status updates from queue `payments.events` were delayed; the backlog drained within 4 minutes of recovery.
- No data loss.

## Timeline (UTC)
- 17:03 - Argo CD auto-sync of `orders-api-prod` to 4.26.0 starts the PreSync hook Job `orders-db-migrate`.
- 17:04 - Flyway starts V212 and takes a `ShareLock` on `orders`. Order inserts start waiting. Impact begins.
- 17:09 - CheckoutApiHighErrorRate pages `checkout-primary`.
- 17:13 - Tempo traces show orders-api `POST /orders` timing out after 10 s; `orders-primary` paged.
- 17:15 - `/incident new` creates `#inc-20260811-orders-table-lock`; SEV1 declared; IC joins.
- 17:18 - Status page posted; `#exec-incidents` notified.
- 17:19 - `pg_stat_activity` shows the Flyway session running `CREATE INDEX` for 15 minutes, with 60 orders-api sessions waiting behind it.
- 17:23 - `argocd app terminate-op orders-api-prod`, auto-sync disabled, Job deleted. The lock is still held.
- 17:26 - `pg_terminate_backend` on the Flyway backend; PostgreSQL rolls back the build and releases the lock.
- 17:37 - Checkout error ratio back at baseline. Impact ends.
- 21:40 - orders-api 4.26.1 with the rewritten V212 deployed; the concurrent build finishes at 22:32 without blocking writes.

## Root cause
V212 added an index for the new order history page. Without `CONCURRENTLY`, PostgreSQL's `CREATE INDEX` takes a SHARE lock on the table for the entire build. That lock allows reads but blocks `INSERT`, `UPDATE` and `DELETE`. The `orders` table holds about 140 million rows, so the build would have run for around 40 minutes, and every checkout needs an insert into `orders`.

The migration looked harmless before release. Staging's `orders` table has about 2 million rows, and the same index was built there in 6 seconds. The author had first written the statement with `CONCURRENTLY`, but Flyway runs every migration inside a transaction by default, and the local run failed with "CREATE INDEX CONCURRENTLY cannot run inside a transaction block". The keyword was removed to make the migration pass, instead of marking the migration non-transactional. Neither code review nor CI checked for lock-heavy DDL.

The outage also lasted longer than it had to. The stuck PreSync hook looked like a normal deploy in progress, and deleting the Job did not release the lock, because the PostgreSQL backend kept building the index after its client was gone.

## Detection
CheckoutApiHighErrorRate paged five minutes after impact started, but nothing alerted on the cause: there was no alert for a long-running migration Job or for lock waits in `orders-db`. Fifteen minutes passed before the errors were linked to the deploy.

## Resolution and recovery
Writes recovered two minutes after `pg_terminate_backend`. Auto-sync stayed disabled so that a sync retry could not start the hook again. V212 was then rewritten as `CREATE INDEX CONCURRENTLY IF NOT EXISTS` with `executeInTransaction=false`. Staging had already applied the original V212, so `flyway repair` was run to realign the schema history with the edited file. Release 4.26.1 was deployed at 21:40, outside peak hours, and auto-sync was re-enabled.

## What went well
- The status page went up 3 minutes after the SEV1 was declared.
- Terminating the blocking session restored writes quickly, with no data loss.

## What went poorly
- No alert pointed at the migration or at lock waits.
- Three minutes were lost assuming that deleting the Job would release the lock.
- An index build on the largest table ran at 17:00.

## Action items
| ID | Action | Owner | Due | Status |
|---|---|---|---|---|
| REL-344 | Add the squawk migration linter to orders-api CI (GitHub Actions); fail PRs on lock-heavy DDL such as `CREATE INDEX` without `CONCURRENTLY` | Orders | 2026-08-28 | Done |
| REL-345 | Set `lock_timeout = 5s` for all migration sessions via Flyway `initSql` in Job `orders-db-migrate` | Orders | 2026-08-21 | Done |

## Lessons learned
A schema migration is a production change with its own blast radius, and a clean run in staging says little about how long it will hold a lock in production, where the table is seventy times larger. Our two actions cover different failure modes. A 5-second `lock_timeout` would not have stopped V212 itself, because the SHARE lock was granted immediately and then held for the whole build; it protects against the related trap where DDL waits behind a long transaction and every query queues up behind the DDL. The squawk linter catches the mistake we actually made, in review. We also learned that stopping the client is not the same as stopping the query: when a migration holds a lock, the fix has to happen in the database.
