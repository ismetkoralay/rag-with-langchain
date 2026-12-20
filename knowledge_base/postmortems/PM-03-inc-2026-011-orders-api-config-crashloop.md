---
doc_id: PM-03
title: "INC-2026-011: orders-api CrashLoopBackOff after a renamed ConfigMap key in release 4.18.0"
type: postmortem
incident_id: INC-2026-011
incident_date: 2026-03-09
severity: SEV2
duration_minutes: 26
services: [orders-api, checkout-api]
team: orders
alerts: [OrdersApiPodCrashLooping, CheckoutApiHighErrorRate]
related: [RB-08, RB-23, RB-01]
---
# INC-2026-011: orders-api CrashLoopBackOff after a renamed ConfigMap key in release 4.18.0

## Summary
On Monday 2026-03-09 every orders-api pod went into CrashLoopBackOff shortly after Argo CD synced release 4.18.0. The release renamed the key `PAYMENTS_EVENTS_QUEUE` in ConfigMap `orders-api-config` to `PAYMENT_EVENTS_QUEUE`, but the application still required the property `payments.events.queue`. Each container exited at startup with "Missing required property payments.events.queue".

Because orders-api could not start, checkout-api could not create orders and roughly 3,100 checkout attempts failed over 26 minutes. The Orders on-call rolled back to 4.17.2 with Argo CD, which restored the old key and brought all pods back. No orders or payment events were lost.

## Impact
- About 3,100 failed checkout attempts between 10:04 and 10:30 UTC.
- Payment confirmations were delayed: about 1,400 messages queued in `payments.events` and drained within 3 minutes after recovery.
- Status page `status.brightcart.example` showed "Checkout degraded" from 10:20 to 10:34.

## Timeline (UTC)
- 10:02 - Argo CD auto-syncs `orders-api-prod` to release 4.18.0. PreSync Job `orders-db-migrate` completes with no new migrations.
- 10:03 - ConfigMap `orders-api-config` is updated. Config reload shuts down the running 4.17.2 pods; they restart with the new key.
- 10:04 - All orders-api pods fail at startup. checkout-api starts returning 5xx on order creation.
- 10:07 - OrdersApiPodCrashLooping fires and pages `orders-primary`.
- 10:09 - CheckoutApiHighErrorRate fires and pages `checkout-primary`.
- 10:10 - Orders on-call acknowledges.
- 10:12 - SEV2 declared with `/incident new`; channel `#inc-20260309-orders-crashloop`. IC joins from `incident-commanders`.
- 10:15 - `kubectl -n orders logs <pod> --previous` shows "Missing required property payments.events.queue".
- 10:18 - `argocd app diff` shows the renamed ConfigMap key.
- 10:20 - Status page updated.
- 10:21 - Auto-sync disabled with `argocd app set orders-api-prod --sync-policy none`; `argocd app rollback orders-api-prod 212` to 4.17.2.
- 10:25 - All pods Ready; `payments.events` backlog starts draining.
- 10:30 - checkout-api 5xx ratio back under 0.5%. Incident mitigated.
- 11:40 - Key name reverted in `brightcart/deploy-charts`; auto-sync re-enabled.

## Root cause
The 4.18.0 release combined two changes that were meant to ship together but did not. A configuration clean-up pull request in `brightcart/deploy-charts` renamed the key to `PAYMENT_EVENTS_QUEUE` so that it matched the naming used by payments-api. The matching application change, which would have bound the new name, sat in a separate orders-api pull request that was not part of 4.18.0. orders-api binds `payments.events.queue` through a validated `@ConfigurationProperties` class, so with the old key gone Spring refused to start and the container exited with code 1.

The change also hit the pods that were already running. At the time, orders-api had Spring Cloud Kubernetes config reload enabled with the `shutdown` strategy, so when Argo CD updated `orders-api-config`, the healthy 4.17.2 pods shut down and restarted with the broken configuration. A normal rolling update would have stopped after the first failing pod; the reload turned a bad release into a full outage. Staging did not catch it because the pull request changed only `values-prod.yaml`, so staging kept the old key.

## Detection
OrdersApiPodCrashLooping paged 3 minutes after impact started, and CheckoutApiHighErrorRate followed 2 minutes later. Detection was fast. The `--previous` logs made the cause obvious within 5 minutes of acknowledging.

## Resolution and recovery
The IC chose rollback over a forward fix, following the rollback-before-roll-forward rule (RB-23). After disabling auto-sync, the on-call rolled back to history ID 212 (4.17.2). This restored the old ConfigMap key and all pods became Ready within 4 minutes. The forward fix was a one-line revert of the key name in the chart.

## What went well
- The alert fired quickly and pointed to the right runbook (RB-08).
- The rollback worked on the first attempt and needed no database action.
- Payment events waited safely in the quorum queue.

## What went poorly
- Chart changes and application changes are reviewed and merged separately, with no check that they agree.
- Config reload with the `shutdown` strategy made a ConfigMap change restart every pod at once.
- Staging and production values had drifted, so staging tested a different configuration.

## Action items
| ID | Action | Owner | Due | Status |
|---|---|---|---|---|
| REL-251 | Validate ConfigMap keys against the application's required properties in CI | Orders | 2026-04-10 | Done |
| REL-252 | Deploy orders-api as a canary with Argo Rollouts (10% for 10 min) | Platform | 2027-01-31 | In progress |
| REL-253 | Disable Spring Cloud Kubernetes config reload in orders-api | Orders | 2026-03-20 | Done |

## Lessons learned
Configuration is part of the release, and it can break a service as completely as code. In this incident the code was fine and the chart was fine on its own; the failure lived in the gap between two repositories that nobody checked together. We also learned that convenience features like live config reload change the blast radius of a bad change: they remove the safety a rolling update normally gives. We now validate configuration against what the application needs before merge and have turned off config reload. Once canary releases are in place, the next mismatch should stop at a single canary pod.
