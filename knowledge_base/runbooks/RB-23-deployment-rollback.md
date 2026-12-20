---
doc_id: RB-23
title: Rolling back a deployment with Argo CD
type: runbook
services: [checkout-api, payments-api, orders-api, catalog-search-api, inventory-sync, courier-dispatch, notification-worker, auth-service, edge-gateway]
team: platform
alerts: []
related: [RB-26, RB-25, RB-24, RB-08, PM-03, PM-04]
last_reviewed: 2026-11-16
---
# Rolling back a deployment with Argo CD

## Overview
Every production service in `bc-prod-euc1` is deployed by Argo CD (`argocd.bc.internal`) from the Helm charts in `brightcart/deploy-charts`. Each service has one Argo CD app named `<service>-prod`, for example `checkout-api-prod`. A rollback re-applies a revision from the app's deployment history. It does not change Git, and it does not undo database migrations.

## When to use
- A release is the likely cause of a page: errors, crash loops or latency started within minutes of a sync.
- During a SEV1 or SEV2 the rule is **rollback before roll-forward**: if a recent deploy is a plausible cause, roll back first and debug afterwards. Do not ship a hotfix forward while customers are affected.
- During the Fresh Friday freeze (Fridays 14:00-20:00 UTC) a rollback counts as a fix, so the IC must approve it in the incident channel.

If the bad release ran a database migration (orders-api, Job `orders-db-migrate`), read RB-25 before rolling back.

## Impact
A rollback is a normal rolling update of the service's pods, with no downtime when the Deployment has more than one replica. Afterwards the app shows `OutOfSync` in Argo CD, because the live state no longer matches Git. This is expected. Auto-sync stays off until someone turns it back on; if nobody does, later merges to `deploy-charts` are not deployed.

## Diagnosis
1. Check that a sync lines up with the start of the problem. The Grafana dashboard **Argo CD / Application Overview** (`grafana.bc.internal`) shows syncs as annotations; filter on the app name.
2. Log in and list the deployment history:
   ```bash
   argocd login argocd.bc.internal --sso
   argocd app history checkout-api-prod
   ```
   ```
   ID  DATE                           REVISION
   87  2026-11-03 09:12:40 +0000 UTC  3f2a9c1
   88  2026-11-10 10:05:12 +0000 UTC  b71e04d
   89  2026-11-12 13:41:57 +0000 UTC  e0c5d88
   ```
   The last row is what is running now. You want the last known-good ID (here `88`).
3. Confirm which image a revision deployed:
   ```bash
   git -C deploy-charts show b71e04d:charts/checkout-api/values-prod.yaml | grep -A2 '^image:'
   ```

## Mitigation
1. Say in the incident channel which app you are rolling back and to which history ID.
2. Disable auto-sync first. Argo CD refuses to roll back an app that has auto-sync enabled, and with auto-sync on it would re-sync the bad revision from Git anyway:
   ```bash
   argocd app set checkout-api-prod --sync-policy none
   ```
3. Roll back:
   ```bash
   argocd app rollback checkout-api-prod 88
   ```
4. Verify:
   ```bash
   argocd app get checkout-api-prod   # Health: Healthy; Sync: OutOfSync is expected
   kubectl -n checkout rollout status deployment/checkout-api --timeout=5m
   kubectl -n checkout get deploy checkout-api -o jsonpath='{.spec.template.spec.containers[0].image}'
   ```
   Then check that the alert that triggered the rollback resolves and that error rate and latency are back to baseline.
5. Fix Git with a normal PR to `brightcart/deploy-charts`: revert the image tag in `charts/<service>/values-prod.yaml`, or merge the real fix.
6. Re-enable auto-sync **only after the fix is merged**. If you turn it on earlier, Argo CD immediately deploys the bad revision again:
   ```bash
   argocd app set checkout-api-prod --sync-policy automated --self-heal --auto-prune
   ```
7. Post the rollback time and the re-enable time in the incident channel for the Scribe.

Example: in INC-2026-011 (PM-03), orders-api 4.18.0 crash-looped because the ConfigMap key `PAYMENTS_EVENTS_QUEUE` had been renamed to `PAYMENT_EVENTS_QUEUE`. Rolling `orders-api-prod` back to 4.17.2 ended the 26-minute SEV2.

## Escalation
- `argocd` CLI or UI unavailable, or the rollback hangs in `Progressing`: page `platform-primary`.
- The error "rollback cannot be initiated when auto-sync is enabled" means step 2 was skipped.
- Still broken after the rollback: the deploy was probably not the cause. Tell the IC and continue with the service runbook.

## Related
- RB-26 Incident response and severity levels
- RB-25 Failed database migration (Flyway)
- RB-24 Using kill switches (Unleash): faster than a rollback when a kill switch covers the change
- RB-08 OrdersApiPodCrashLooping
- PM-03 INC-2026-011, PM-04 INC-2026-014
