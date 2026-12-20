---
doc_id: PM-13
title: "INC-2026-047: Card auth timeouts after pgbouncer-payments saturated in a flash sale"
type: postmortem
incident_id: INC-2026-047
incident_date: 2026-10-30
severity: SEV1
duration_minutes: 19
services: [payments-api, pgbouncer-payments, payments-db]
team: payments
alerts: [PgBouncerClientWaitHigh, PaymentsAuthFailureRateHigh]
related: [RB-07, RB-04, RB-05, RB-26]
---
# INC-2026-047: Card auth timeouts after pgbouncer-payments saturated in a flash sale

## Summary
On Friday 2026-10-30, six minutes into the Fresh Friday flash sale, card authorisations started timing out. From 16:06 to 16:25 UTC card auth success, excluding issuer declines, fell as low as 72%. Both PSPs were healthy. The payments-api HorizontalPodAutoscaler had scaled from 12 to its maximum of 40 pods, each with a HikariCP pool of 20 connections: 800 application connections, plus 4 per pod for the outbox relay, competing for a PgBouncer pool of 40 server connections. `cl_waiting` on `pgbouncer-payments` peaked at 914.

We mitigated by capping the HPA at 24 pods and raising `default_pool_size` from 40 to 80, both live with IC approval during the change freeze. The following Monday we reduced the HikariCP pool to 10 per pod. The combination is now the sizing rule in RB-07.

## Impact
- 19 minutes of card authorisation timeouts; success below 80% for 7 minutes (SEV1).
- About 2,600 failed authorisations (`BC-DB-TIMEOUT`); about 1,700 orders not completed during peak sale traffic.
- No double charges.

## Timeline (UTC)
- 16:00 - Fresh Friday flash sale starts; checkout traffic triples.
- 16:03 - HPA scales payments-api 12 -> 28 pods on CPU.
- 16:05 - HPA reaches `maxReplicas` 40. Client connections to `pgbouncer-payments` reach about 960.
- 16:06 - First `HikariPool-1 - Connection is not available, request timed out after 3000ms` errors. Card auths fail with `BC-DB-TIMEOUT`.
- 16:08 - PgBouncerClientWaitHigh (`cl_waiting` > 50 for 2m) pages `payments-primary`.
- 16:10 - On-call acks. `SHOW POOLS;` shows `sv_active` 40, `sv_idle` 0, `cl_waiting` 914, `maxwait` 11 s.
- 16:11 - Card auth success below 80%.
- 16:12 - `/incident new`; channel `#inc-20261030-pgbouncer-payments`; SEV1 declared.
- 16:14 - PSP failover rejected: **Payments / PSP Health** shows normal `PN-*` codes; failures are all `BC-DB-TIMEOUT`.
- 16:15 - `payments-db`: CPU 41%, 52 backends of `max_connections` 400. The database has headroom; the pool does not.
- 16:16 - IC approves two changes inside the Fresh Friday freeze.
- 16:17 - `argocd app set payments-api-prod --sync-policy none`, then HPA patched to `maxReplicas` 24. Pods scale down. PaymentsAuthFailureRateHigh fires (failures above 5% since 16:07).
- 16:18 - `SET default_pool_size = 80;` on the `pgbouncer-payments` admin console. PgBouncer Helm values updated in Git.
- 16:20 - `cl_waiting` below 50. Card auth success back above 99%.
- 16:25 - Success stable above 99% for 5 minutes. Incident mitigated.
- 2026-11-02 10:30 - payments-api released with `SPRING_DATASOURCE_HIKARI_MAXIMUM_POOL_SIZE=10` and HPA `maxReplicas` 24 in `brightcart/deploy-charts`; auto-sync re-enabled.

## Root cause
Three settings were each reasonable alone but never checked together: HPA `maxReplicas` 40, raised in September for the expected flash sale load; a HikariCP pool of 20, a template default from when payments-api ran 6 pods; and a PgBouncer `default_pool_size` of 40, sized for normal traffic. At 40 pods the theoretical demand was 40 x 20 = 800 connections from the main pool, plus 160 from the outbox relay, against 40 server connections, a ratio of 20 to 1.

PgBouncer did what it is designed to do and queued the excess. Card authorisation requests held their HikariCP connection while their query waited in the PgBouncer queue, so the pods' own pools emptied and new requests timed out after 3 seconds. More traffic made the HPA add pods, which added clients to the same queue: scaling out made things worse.

## Detection
PgBouncerClientWaitHigh paged 2 minutes after the first timeouts and pointed straight at the cause. PaymentsAuthFailureRateHigh, with its 10-minute `for`, paged only at 16:17, nine minutes later.

## Resolution and recovery
We capped the HPA at 24 pods and doubled the PgBouncer pool to 80, well inside the RDS limit of 400 connections. Queues drained within 3 minutes. On 2026-11-02 we lowered the app pool to 10: 24 pods x 10 = 240 client connections, three times the pool of 80.

## What went well
- The PgBouncer alert identified the bottleneck immediately.
- Error codes ruled out a PSP failover within minutes, as RB-04 describes.

## What went poorly
- Nobody owned the relationship between HPA limits, app pools and PgBouncer pools.
- The September `maxReplicas` change was not load-tested against the database path.
- Disabling Argo CD auto-sync before the HPA patch was nearly missed.

## Action items
| ID | Action | Owner | Due | Status |
|---|---|---|---|---|
| REL-402 | CI check in `brightcart/deploy-charts`: fail if `maxReplicas x app pool > 3 x default_pool_size` or if PgBouncer server connections exceed 75% of RDS `max_connections` | Payments | 2026-11-20 | Done |
| REL-403 | Load test payments-api at twice Fresh Friday peak, including the PgBouncer path, before each flash sale | Payments | 2026-12-11 | Done |

## Lessons learned
Autoscaling an application does not scale the things it depends on. Every new payments-api pod added connection demand to a fixed-size PgBouncer pool, so during the sale the autoscaler turned a busy afternoon into an outage. Connection limits form one budget from the application pool, through PgBouncer, to RDS `max_connections`, and that budget has to be checked whenever any part of it changes. We now enforce that budget in CI instead of relying on someone remembering the arithmetic.
