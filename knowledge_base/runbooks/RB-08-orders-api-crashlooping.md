---
doc_id: RB-08
title: OrdersApiPodCrashLooping
type: runbook
services: [orders-api]
team: orders
alerts: [OrdersApiPodCrashLooping]
related: [RB-23, RB-25, RB-07, RB-02, PM-03, PM-09]
last_reviewed: 2026-10-14
---
# OrdersApiPodCrashLooping

## Overview
orders-api (Java, Spring Boot, namespace `orders`) creates orders for checkout-api and consumes `payments.events` from RabbitMQ. When its pods crash at startup, checkout cannot create orders. In practice almost every orders-api crashloop comes from one of three places: a bad or missing key in ConfigMap `orders-api-config`, a failed Flyway PreSync Job `orders-db-migrate`, or no database connection through `pgbouncer-orders`. Memory and Redis problems are a checkout-api pattern (RB-02); orders-api does not use Redis.

During INC-2026-011, Spring Cloud Kubernetes config reload restarted every replica when the ConfigMap changed, so a bad key took down all pods at once. Reload was disabled under REL-253. Today a bad ConfigMap breaks only pods started after the change, and the rolling update stalls while old pods keep serving. Any later restart of an old pod will crash it too, so fix it quickly.

## Alert
```promql
increase(kube_pod_container_status_restarts_total{namespace="orders", container="orders-api"}[10m]) > 3
```
More than 3 restarts in 10 minutes. Label `severity=page`, routed to PagerDuty rotation `orders-primary`. Annotation `runbook_url: https://runbooks.bc.internal/RB-08`.

## Impact
Checkout fails at order creation, so CheckoutApiHighErrorRate (RB-01) usually follows within a few minutes. Payment events wait in the `payments.events` quorum queue until consumers return; nothing is lost, but paid orders are not confirmed in the meantime. During INC-2026-011 about 3,100 checkouts failed in 26 minutes.

## Diagnosis
1. Check the pods and when the last deploy happened. Open Grafana dashboard "Orders / API Overview" (panels "Pod restarts" and "Deployed version").
   ```bash
   kubectl -n orders get pods -l app.kubernetes.io/name=orders-api
   argocd app history orders-api-prod | tail -3
   ```
2. Read the log of the crashed container, not the new one:
   ```bash
   kubectl -n orders logs <pod> --previous --tail=80
   kubectl -n orders describe pod <pod> | grep -A5 "Last State"
   ```
   Exit code 1 with a Spring error is the usual case. Match the error:
   - `Missing required property payments.events.queue` (or any `Missing required property`) -> config problem, go to step 3.
   - `FlywayValidateException` or `Validate failed: Migrations have failed validation` -> migration problem, go to step 4.
   - `HikariPool-1 - Connection is not available` or `Connection to pgbouncer-orders.orders.svc:6432 refused` -> database path, go to step 5.
3. Config: compare the live ConfigMap with the previous revision.
   ```bash
   kubectl -n orders get configmap orders-api-config -o yaml
   argocd app diff orders-api-prod --revision <previous-git-sha>
   ```
   Look for renamed or deleted keys. The queue key must be `PAYMENTS_EVENTS_QUEUE` (bound to `payments.events.queue`), not `PAYMENT_EVENTS_QUEUE`.
4. Migration: the PreSync hook must finish before new pods start.
   ```bash
   kubectl -n orders get jobs -l app.kubernetes.io/name=orders-db-migrate
   kubectl -n orders logs job/orders-db-migrate --tail=50
   argocd app get orders-api-prod --show-operation
   ```
   A failed or hanging migration is handled in RB-25.
5. Database path: check that `pgbouncer-orders` is up and whether clients are waiting.
   ```bash
   kubectl -n orders get pods -l app.kubernetes.io/name=pgbouncer-orders
   kubectl -n orders exec deploy/pgbouncer-orders -- psql -p 6432 -U pgbouncer pgbouncer -c "SHOW POOLS;"
   ```
   `cl_waiting` above 50 means pool exhaustion, see RB-07.

## Mitigation
1. **Roll back with Argo CD** if the crashloop started after a sync (RB-23). This is the default during SEV1/SEV2 and is allowed in the Fresh Friday freeze with IC approval.
   ```bash
   argocd app set orders-api-prod --sync-policy none
   argocd app history orders-api-prod
   argocd app rollback orders-api-prod <history-id>
   ```
   Rolling back over an already applied migration is safe: `orders-db-migrate` runs with `FLYWAY_IGNORE_MIGRATION_PATTERNS=*:future`.
2. **Fix config in Git** if rollback is not possible: correct `charts/orders-api/values-prod.yaml` in `brightcart/deploy-charts` and sync. Do not `kubectl edit` the ConfigMap; the next sync overwrites it.
3. **Migration failure**: do not delete the Job or re-sync repeatedly. Follow RB-25.
4. **pgbouncer-orders down**: `kubectl -n orders rollout restart deployment/pgbouncer-orders`. If `orders-db` itself is unreachable, page `data-primary`.

Re-enable auto-sync only after the fix is merged to Git.

## Escalation
- Primary: `orders-primary`. Database or PgBouncer: `data-primary`.
- If checkout is failing, declare at least SEV2 with `/incident new` and post in `#incidents`.
- Non-urgent follow-ups go to `#team-orders`.

## Related
- RB-23 Rolling back a deployment with Argo CD
- RB-25 Failed database migration (Flyway)
- RB-07 PgBouncerClientWaitHigh
- RB-02 CheckoutApiPodCrashLooping (memory/Redis causes, different service)
- PM-03 INC-2026-011, PM-09 INC-2026-033
