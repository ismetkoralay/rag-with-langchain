---
doc_id: RB-25
title: Failed database migration (Flyway)
type: runbook
services: [orders-api]
team: orders
alerts: []
related: [RB-23, RB-26, RB-01, RB-08, PM-09]
last_reviewed: 2026-09-14
---
# Failed database migration (Flyway)

## Overview
orders-api schema changes are Flyway migrations (`V<n>__<description>.sql`) in the orders-api repo under `src/main/resources/db/migration`. They run against `orders-db` in the Kubernetes Job `orders-db-migrate`, an Argo CD **PreSync hook** of `orders-api-prod`: Argo CD only updates the orders-api Deployment after the Job succeeds. The Job connects to `orders-db` directly, not through `pgbouncer-orders`, with `application_name=orders-db-migrate`.

Two guards were added after INC-2026-033 (PM-09):
- Every migration session runs with `lock_timeout = 5s` (Flyway `initSql`), so DDL that cannot get its lock within 5 seconds fails instead of queueing in front of application queries (REL-345).
- The squawk linter runs in GitHub Actions on every new migration and fails the PR on unsafe statements, such as `CREATE INDEX` without `CONCURRENTLY` (REL-344).

## When to use
- Argo CD shows `orders-api-prod` stuck in the PreSync phase, or the sync failed on hook `orders-db-migrate`.
- The Job failed, or has run for more than 5 minutes (most migrations finish in under a minute).
- Order writes time out, or CheckoutApiHighErrorRate (RB-01) fires right after an orders-api sync.

## Impact
A migration that failed and released its locks is usually harmless: the old orders-api pods keep running because the Sync phase never started. A migration that **still holds a lock** on a hot table is a SEV1 candidate. In INC-2026-033 a plain `CREATE INDEX` on `orders` blocked all order inserts.

## Diagnosis
1. Check the hook and the Job:
   ```bash
   argocd app get orders-api-prod
   kubectl -n orders get job orders-db-migrate
   kubectl -n orders logs job/orders-db-migrate --tail=50
   ```
   `canceling statement due to lock timeout` in the log means the 5-second `lock_timeout` stopped the migration before it blocked anything. Find the long transaction that holds the lock (step 3), then retry the sync later.
2. Connect to `orders-db` (database `orders`) as `orders_admin`; credentials are in Secrets Manager `prod/orders/db-admin`. Find the migration session:
   ```sql
   SELECT pid, state, wait_event_type, now() - query_start AS running_for, left(query, 80)
   FROM pg_stat_activity
   WHERE application_name = 'orders-db-migrate';
   ```
3. See who is waiting on whom:
   ```sql
   SELECT pid, pg_blocking_pids(pid) AS blocked_by, left(query, 60)
   FROM pg_stat_activity
   WHERE cardinality(pg_blocking_pids(pid)) > 0;

   SELECT l.pid, l.mode, l.granted
   FROM pg_locks l JOIN pg_class c ON c.oid = l.relation
   WHERE c.relname = 'orders';
   ```
   If the migration holds `ShareLock` (plain `CREATE INDEX`) or `AccessExclusiveLock` (most `ALTER TABLE`) and application sessions wait behind it, customers are affected now.

## Mitigation
1. If writes are blocked, declare an incident (RB-26). Do not wait for the migration to finish: index builds on `orders` take tens of minutes.
2. Stop Argo CD from retrying the hook, then delete the Job:
   ```bash
   argocd app terminate-op orders-api-prod
   argocd app set orders-api-prod --sync-policy none
   kubectl -n orders delete job orders-db-migrate
   ```
3. Deleting the Job does **not** release the lock: the Postgres backend keeps running the statement. Terminate it:
   ```sql
   SELECT pg_terminate_backend(<pid>);  -- pid from Diagnosis step 2
   ```
   PostgreSQL rolls back the migration's transaction. Re-run the lock query; waiting sessions should clear within a minute.
4. Check the schema history with `flyway info`. Run `flyway repair` before the next attempt if the version shows `Failed`, or if a migration file was edited after it was applied in any environment (checksum mismatch). A rolled-back transactional migration simply stays `Pending`. A failed `CREATE INDEX CONCURRENTLY` leaves an `INVALID` index: drop it with `DROP INDEX CONCURRENTLY` first.
5. Fix the migration instead of retrying it. For indexes, use `CREATE INDEX CONCURRENTLY IF NOT EXISTS` in its own non-transactional migration. Flyway runs each migration in a transaction by default and `CONCURRENTLY` cannot run inside one, so add a script config file next to the migration:
   ```properties
   # V212__orders_customer_created_idx.sql.conf
   executeInTransaction=false
   ```
   Keep one statement per non-transactional migration.
6. Ship the fixed release, then re-enable auto-sync (RB-23). Never build indexes on large tables during the Fresh Friday freeze (Fridays 14:00-20:00 UTC); prefer late evening.

Rolling back orders-api (RB-23) does not undo an applied migration. To reverse one, write a new forward migration.

## Escalation
- `orders-db` itself unhealthy (CPU, storage, failover): page `data-primary`.
- Unsure whether to terminate: the IC decides. If writes are blocked, the default is to terminate.
- Migration authors and reviews: Orders team (`orders-primary`).

## Related
- RB-23 Rolling back a deployment with Argo CD
- RB-26 Incident response and severity levels
- RB-01 CheckoutApiHighErrorRate, RB-08 OrdersApiPodCrashLooping
- PM-09 INC-2026-033
