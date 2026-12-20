---
doc_id: RB-07
title: PgBouncerClientWaitHigh (connection exhaustion)
type: runbook
services: [payments-api, orders-api]
team: payments
alerts: [PgBouncerClientWaitHigh]
related: [RB-04, RB-06, RB-23, PM-13]
last_reviewed: 2026-11-06
---
# PgBouncerClientWaitHigh (connection exhaustion)

## Overview
payments-api and orders-api reach their databases through PgBouncer in `pool_mode = transaction`: `pgbouncer-payments` (namespace `payments`) in front of `payments-db`, and `pgbouncer-orders` (namespace `orders`) in front of `orders-db`. `cl_waiting` counts application connections queued because every server connection is busy. Queued queries then time out inside the application; in payments-api they show up as card auth failures with error code `BC-DB-TIMEOUT`.

Current settings: `pgbouncer-payments` `default_pool_size` 80 (was 40 before INC-2026-047), `max_client_conn` 2000; `pgbouncer-orders` `default_pool_size` 60. `payments-db` has RDS `max_connections` 400.

## Alert
```promql
sum by (job) (pgbouncer_pools_client_waiting_connections{database!="pgbouncer"}) > 50
```
- `for: 2m`, label `severity=page`. `job="pgbouncer-payments"` pages `payments-primary`; `job="pgbouncer-orders"` pages `orders-primary`.
- `runbook_url`: `https://runbooks.bc.internal/RB-07`

## Impact
Every query waits in the queue. For payments, card authorisations time out (SEV1 if card auth success is below 80% for more than 5 minutes). For orders, order creation and status updates slow down.

## Diagnosis
1. Open Grafana dashboard **PgBouncer / Pools**: "Clients waiting", "Server connections active/idle", "Max wait (s)". Compare with **Payments / PSP Health**.
2. Open the admin console:
   ```bash
   kubectl -n payments exec -it deploy/pgbouncer-payments -- \
     psql -h 127.0.0.1 -p 6432 -U pgbouncer pgbouncer -c 'SHOW POOLS;'
   ```
   `sv_active` equal to `default_pool_size` with `sv_idle` 0 and a growing `maxwait` means the pool is exhausted. `SHOW CLIENTS;` shows which pods hold connections.
3. Check whether the app scaled out: `kubectl -n payments get hpa payments-api`.
4. Check whether server connections are stuck on slow work. On `payments-db`:
   ```sql
   SELECT state, count(*), max(now() - xact_start) AS oldest
   FROM pg_stat_activity
   WHERE datname = 'payments' AND backend_type = 'client backend'
   GROUP BY state;
   ```
   Many `idle in transaction` sessions or a large `oldest` point to a slow query or a lock; fix that first.
5. Check RDS headroom: `SELECT count(*) FROM pg_stat_activity;` against `max_connections` 400.

## Sizing rule
Since INC-2026-047, every change to HPA limits, app pool size or PgBouncer pools must pass both checks:
1. **Client side:** `maxReplicas x app pool size <= 3 x default_pool_size`. payments-api today: 24 x 10 = 240 = 3 x 80. During the incident it was 40 x 20 = 800 against a pool of 40. Each payments-api pod also opens 4 connections for its outbox relay, so total clients = pods x (app pool + 4); keep that far below `max_client_conn` 2000.
2. **Server side:** the `default_pool_size` of every PgBouncer pool on an RDS instance, plus direct connections (migrations, monitoring, admin), must stay at or below 75% of `max_connections`: 300 of 400 on `payments-db`.

The app pool is HikariCP `spring.datasource.hikari.maximum-pool-size` (env `SPRING_DATASOURCE_HIKARI_MAXIMUM_POOL_SIZE`) in the Helm values in `brightcart/deploy-charts`.

## Mitigation
1. **Cap the scale-out** if the HPA grew beyond the sizing rule. Disable auto-sync first or Argo CD reverts the patch:
   ```bash
   argocd app set payments-api-prod --sync-policy none
   kubectl -n payments patch hpa payments-api -p '{"spec":{"maxReplicas":24}}'
   ```
2. **Raise the pool** only if the server-side rule allows it and `payments-db` CPU is below 70%. In the admin console, `SET default_pool_size = <n>;` applies to new server connections at once. It is lost when the pod restarts, so commit it to `brightcart/deploy-charts`.
3. **Cancel stuck transactions** found in step 4 with `pg_cancel_backend(<pid>)`, or roll back a bad release with RB-23.
4. After the incident, commit HPA and pool changes to Git and re-enable auto-sync: `argocd app set payments-api-prod --sync-policy automated`.

## Escalation
- `payments-primary` or `orders-primary` first; `data-primary` for RDS limits or database CPU.
- During the Fresh Friday freeze (Fridays 14:00-20:00 UTC) every change needs IC approval.

## Related
- RB-04 PaymentsAuthFailureRateHigh
- RB-06 PostgresReplicationLagHigh
- RB-23 Rolling back a deployment with Argo CD
- PM-13 (INC-2026-047)
