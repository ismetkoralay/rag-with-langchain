---
doc_id: RB-02
title: CheckoutApiPodCrashLooping
type: runbook
services: [checkout-api]
team: checkout
alerts: [CheckoutApiPodCrashLooping]
related: [RB-01, RB-21, RB-23, RB-30, RB-08]
last_reviewed: 2026-10-19
---
# CheckoutApiPodCrashLooping

## Overview
checkout-api pods in namespace `checkout` are restarting repeatedly. For checkout-api two causes explain almost every case:
1. **OOMKilled** because `GOMEMLIMIT` does not match the container memory limit.
2. **Startup failure connecting to Redis `session-cache`**: checkout-api pings Redis before it reports ready and exits if the ping fails.

This runbook is checkout-specific. orders-api crashes (renamed config keys, Flyway migrations) are covered by RB-08.

## Alert
```promql
increase(kube_pod_container_status_restarts_total{namespace="checkout", container="checkout-api"}[10m]) > 3
```
- More than 3 restarts in 10 minutes for any checkout-api pod (the window is in the expression; no extra `for`).
- `severity=page`, routed to PagerDuty `checkout-primary`.

## Impact
The Deployment's HPA keeps `minReplicas: 6`. A few crashing pods only reduce capacity; if every pod crashes, checkout is down (SEV1) and CheckoutApiHighErrorRate (RB-01) follows.

## Diagnosis
1. List pods and restart counts:
   ```bash
   kubectl -n checkout get pods -l app.kubernetes.io/name=checkout-api
   ```
2. Read the last termination reason and exit code:
   ```bash
   kubectl -n checkout get pod <pod> -o jsonpath='{.status.containerStatuses[0].lastState.terminated}'
   ```
   - `reason: OOMKilled`, `exitCode: 137`: memory, go to step 3.
   - `exitCode: 1`: read the logs, go to step 4.
3. **Memory.** Compare the limit with `GOMEMLIMIT`:
   ```bash
   kubectl -n checkout get deploy checkout-api -o jsonpath='{.spec.template.spec.containers[0].resources.limits.memory}{"\n"}{.spec.template.spec.containers[0].env[?(@.name=="GOMEMLIMIT")].value}{"\n"}'
   ```
   The expected pair is limit `1Gi` and `GOMEMLIMIT=900MiB` (about 90% of the limit). If `GOMEMLIMIT` is equal to or above the limit, the Go garbage collector lets the heap grow until the kernel kills the container. Confirm on Grafana **Checkout / Overview**, panel "Container memory vs limit": memory climbs to the limit, then the pod restarts.
4. **Redis at startup.** Read the previous container's logs:
   ```bash
   kubectl -n checkout logs <pod> --previous --tail=50
   ```
   - `fatal: session-cache ping failed: dial tcp ...: i/o timeout`: network path or an ElastiCache failover. Check `session-cache` in the AWS console and RB-21.
   - `fatal: session-cache ping failed: WRONGPASS invalid username-password pair`: the Redis AUTH token was rotated but the pod still has the old one. Secret `checkout-api-redis` is synced by External Secrets from `prod/checkout/redis-auth`.
5. Recent changes: `argocd app history checkout-api-prod` and `kubectl -n checkout get events --sort-by=.lastTimestamp | tail -20`.

## Mitigation
1. **A new release caused it**: roll back per RB-23 (`argocd app set checkout-api-prod --sync-policy none`, then `argocd app rollback checkout-api-prod <history-id>`).
2. **GOMEMLIMIT mismatch**: fix `charts/checkout-api/values-prod.yaml` in `brightcart/deploy-charts` (keys `resources.limits.memory` and `env.GOMEMLIMIT`) so `GOMEMLIMIT` is 90% of the limit, then sync. As a stopgap, with auto-sync disabled:
   ```bash
   kubectl -n checkout set env deploy/checkout-api GOMEMLIMIT=900MiB
   ```
3. **WRONGPASS**: force the secret to refresh instead of waiting up to 1 hour for the next sync, then restart:
   ```bash
   kubectl -n checkout annotate externalsecret checkout-api-redis force-sync=$(date +%s) --overwrite
   kubectl -n checkout rollout restart deploy/checkout-api
   ```
4. **i/o timeout**: do not restart pods that are still running; they keep working on existing connections. Page `data-primary` (RB-21).
5. Re-enable auto-sync (`argocd app set checkout-api-prod --sync-policy automated`) once the fix is merged.

## Escalation
`checkout-primary` -> secondary after 10 minutes -> engineering manager after 20 minutes. Redis problems go to `data-primary`. Questions in `#team-checkout`.

## Related
RB-01 CheckoutApiHighErrorRate, RB-21 RedisMemoryHigh, RB-23 rollback, RB-30 secret rotation, RB-08 OrdersApiPodCrashLooping (different causes).
