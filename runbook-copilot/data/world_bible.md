# Brightcart world bible (synthetic, NOT ingested)

This file defines the fictional company that every knowledge-base document is written about.
It exists so that the documents agree with each other. **Do not ingest this file into the vector store** -
only `knowledge_base/**` (repo root) is the knowledge base. Every name, number, URL and incident here is invented.

## 1. Company
- **Brightcart**: online grocery delivery in Germany, the Netherlands and Austria. ~2M orders/month.
- Peak traffic: Fridays 16:00-20:00 UTC ("Fresh Friday" flash sales).
- All times in documents are **UTC**. Domains use `.example` (public) and `.bc.internal` (internal).
- Public hosts: `www.brightcart.example`, `api.brightcart.example`. Status page: `status.brightcart.example`.

## 2. Platform
- AWS, primary region `eu-central-1`; DR region `eu-west-1` (warm standby for databases only).
- Kubernetes (EKS): prod cluster `bc-prod-euc1`, staging `bc-stg-euc1`.
  Node groups: `general-m6i` (on-demand), `spot-c6i` (spot, stateless workers only).
- GitOps: Argo CD at `argocd.bc.internal`; Helm charts in repo `brightcart/deploy-charts`;
  Argo CD app name = `<service>-prod` (e.g. `checkout-api-prod`). CI = GitHub Actions, images in ECR.
- Ingress: `edge-gateway` (Envoy) in namespace `edge`, behind an AWS NLB.
- TLS: cert-manager + Let's Encrypt, DNS-01 via Route53. Wildcard cert `*.brightcart.example`
  stored in secret `edge-tls-wildcard` (namespace `edge`). Renewal starts 30 days before expiry.
- Observability: kube-prometheus-stack (Prometheus + Alertmanager), Grafana at `grafana.bc.internal`,
  logs in Loki, traces in Tempo (both via Grafana Explore).
  Alertmanager routes `severity=page` to PagerDuty and `severity=ticket` to the team Slack channel.
  Every alert has a `runbook_url` annotation `https://runbooks.bc.internal/<doc_id>`.
  The `Watchdog` alert is sent every minute to an external dead-man's switch (Healthchecks.io check `bc-prod-alertmanager`).
- Feature flags: Unleash at `flags.bc.internal`. Kill switches are prefixed `ks.`:
  - `ks.checkout.recommendations` - disables the "you might have forgotten" widget in checkout (removes the sync call to catalog-search-api)
  - `ks.payments.psp_failover` - routes card authorisations from PayNimbus to OrbitPay
  - `ks.search.fuzzy` - disables fuzzy matching in catalog search
  - `ks.notifications.sms` - pauses all outbound SMS (email continues)
  - `ks.delivery.slot_booking` - hides same-day delivery slots
- Secrets: AWS Secrets Manager, synced into Kubernetes by External Secrets Operator (refresh interval 1h;
  force with `kubectl annotate externalsecret <name> force-sync=$(date +%s) --overwrite`).

## 3. Services
| Service | Namespace | Team | PagerDuty rotation | Tech | Notes |
|---|---|---|---|---|---|
| checkout-api | checkout | Checkout | checkout-primary | Go | SLO 99.9% availability, p95 < 400 ms. Calls payments-api, orders-api, catalog-search-api (recommendations). Carts stored in Redis `session-cache`. |
| payments-api | payments | Payments | payments-primary | Java (Spring Boot) | SLO: card auth success >= 99.5% excluding issuer declines. PSPs: primary **PayNimbus**, backup **OrbitPay**. DB `payments-db` via `pgbouncer-payments`. |
| orders-api | orders | Orders | orders-primary | Java (Spring Boot) | Flyway migrations run as Job `orders-db-migrate` (Argo CD PreSync hook). DB `orders-db` via `pgbouncer-orders`. Consumes queue `payments.events`. |
| catalog-search-api | catalog | Discovery | discovery-primary | Python (FastAPI) | Backed by Amazon OpenSearch domain `bc-catalog-prod`, index alias `products` -> `products_v7`. |
| inventory-sync | catalog | Discovery | discovery-primary | Python CronJob | Schedule `*/15 * * * *`. Pulls stock from the warehouse system **StockPilot** API, updates `orders-db.inventory` and the search index. Pushes metric `inventory_sync_last_success_timestamp`. |
| courier-dispatch | delivery | Delivery | delivery-primary | Go | Consumes queue `courier.assign`. Prefetch set by env `MQ_PREFETCH` (default 20). |
| notification-worker | delivery | Delivery | delivery-primary | Node.js | Consumes `notify.outbound`; retries go to `notify.outbound.retry`. SMS via **TextBeam**, email via Amazon SES. |
| auth-service | identity | Identity | identity-primary | Go | Issues RS256 JWTs. JWKS at `https://api.brightcart.example/.well-known/jwks.json`. Signing keys in Secrets Manager `prod/auth/jwt-signing-keys`, rotated every 90 days. Sessions + refresh tokens in Redis `session-cache`. |
| edge-gateway | edge | Platform | platform-primary | Envoy | Validates JWTs; caches JWKS for 6 h. |

Other rotations: `platform-primary` (Kubernetes, Prometheus, DNS, certificates), `data-primary` (RDS, Redis, RabbitMQ, OpenSearch infra),
`incident-commanders` (IC rota).

## 4. Data stores
- `payments-db`: RDS PostgreSQL 16, Multi-AZ, `max_connections` 400. Read replica `payments-db-ro` (order-status reads).
  After INC-2026-018 a separate replica `payments-db-analytics` serves finance exports.
  PgBouncer `pgbouncer-payments`: pool_mode transaction, `default_pool_size` 80 (was 40 before INC-2026-047), `max_client_conn` 2000.
- `orders-db`: RDS PostgreSQL 16, Multi-AZ, PgBouncer `pgbouncer-orders` (`default_pool_size` 60).
- `session-cache`: ElastiCache Redis 7, `maxmemory-policy volatile-lru`. Node type `cache.r7g.xlarge` (was `cache.r7g.large` before INC-2026-025).
- RabbitMQ: 3-node cluster `mq-prod` in namespace `messaging` (RabbitMQ cluster operator), quorum queues.
  Exchange `orders` (topic) -> queues `courier.assign`, `notify.outbound`. Queue `payments.events` -> consumed by orders-api.
  Management UI: `rabbitmq.bc.internal`.
- OpenSearch `bc-catalog-prod`: 3 data nodes `r6g.large.search`. Disk watermarks low 85%, high 90%, flood_stage 95%.

## 5. Incident process (canonical; detailed in RB-26 and RB-27)
- Severities:
  - **SEV1**: checkout unavailable, or card auth success < 80% for > 5 min, or data loss / security breach. IC mandatory; status page within 15 min; notify `#exec-incidents`.
  - **SEV2**: major feature degraded (search down, delivery slots missing, card auth success 80-95%), or SLO burn rate > 10x for 1 h. IC mandatory; status page within 30 min.
  - **SEV3**: minor degradation with a workaround; owning team handles it, no IC required.
  - **SEV4**: no customer impact.
- Roles: Incident Commander (IC), Ops Lead, Comms Lead, Scribe.
- Paging: ack within 5 min; auto-escalate to secondary after 10 min; to the engineering manager on call after 20 min.
- Slack: run `/incident new` (Incident Bot) which creates `#inc-<yyyymmdd>-<short-name>`; announcements in `#incidents`.
- Postmortems: required for SEV1 and SEV2; draft within 3 business days; reviewed in the Tuesday Incident Review;
  action items are Jira tickets in project `REL`; blameless.
- Change freeze: Fridays 14:00-20:00 UTC ("Fresh Friday freeze"); only fixes approved by the IC.
- Rollback before roll-forward during SEV1/SEV2: `argocd app history <app>` then `argocd app rollback <app> <history-id>`.
  Auto-sync must be disabled first (`argocd app set <app> --sync-policy none`) or Argo CD re-syncs the bad revision.

## 6. Alert catalog
| Alert | Condition | Sev label | Runbook |
|---|---|---|---|
| CheckoutApiHighErrorRate | checkout-api 5xx ratio > 2% for 5m | page | RB-01 |
| CheckoutApiPodCrashLooping | > 3 restarts in 10m | page | RB-02 |
| CheckoutApiLatencyHigh | p95 > 400 ms for 10m | page | RB-03 |
| PaymentsAuthFailureRateHigh | card auth failures excluding `PN-402` > 5% for 10m | page | RB-04 |
| PostgresReplicationLagHigh | `payments-db-ro` lag > 30s for 5m | page | RB-06 |
| PgBouncerClientWaitHigh | `cl_waiting` > 50 for 2m | page | RB-07 |
| OrdersApiPodCrashLooping | > 3 restarts in 10m | page | RB-08 |
| RabbitMQQueueBacklogHigh | ready msgs > 10,000 OR oldest message age > 5m on `courier.assign` / `notify.outbound` | page | RB-09 |
| RabbitMQNodeDown / RabbitMQPartitionDetected | node down > 2m / partition detected | page | RB-10 |
| NotificationDeliveryFailureRateHigh | SMS or email failure ratio > 10% for 15m | ticket | RB-11 |
| OpenSearchClusterRed | cluster status red for 1m | page | RB-12 |
| OpenSearchDiskUsageHigh | any data node disk > 80% | ticket | RB-12 |
| SearchLatencyHigh | catalog-search-api p95 > 800 ms for 10m | page | RB-13 |
| InventorySyncJobFailed | no successful run for 45m (3 missed runs) | page | RB-14 |
| InventorySyncNoUpdates | `inventory_sync_items_updated == 0` for 2 consecutive runs | page | RB-14 |
| CourierAssignmentDelayHigh | p90 order-created -> courier-assigned > 4m for 15m | page | RB-15 |
| EdgeGateway5xxSpike | edge 5xx ratio > 1% for 5m | page | RB-16 |
| CertificateExpiringSoon | cert expires < 14d (ticket) / < 3d (page) | ticket/page | RB-17 |
| NodeFilesystemSpaceFillingUp | root fs predicted full within 4h | page | RB-18 |
| KubeNodeNotReady | node NotReady > 5m | page | RB-19 |
| KubePodPendingTooLong | pod Pending > 10m in prod namespaces | ticket | RB-20 |
| RedisMemoryHigh | used/maxmemory > 90% for 10m (page) or > 80% (ticket), or evictions > 100/s | page/ticket | RB-21 |
| AuthLoginFailureSpike | login failure ratio (excluding `invalid_credentials`) > 15% for 5m | page | RB-22 |
| AlertmanagerDeadMansSwitch | external Healthchecks.io check missed > 10m (pages via PagerDuty directly) | page | RB-28 |
| CoreDNSLatencyHigh | CoreDNS p99 > 250 ms or SERVFAIL ratio > 1% for 5m | page | RB-29 |

## 7. External providers (fictional)
- **PayNimbus** (primary PSP) error codes: `PN-402` issuer declined (not our fault, excluded from alerts),
  `PN-429` rate limited, `PN-503` PSP unavailable, `PN-504` PSP timeout. Status page `status.paynimbus.example`.
- **OrbitPay** (backup PSP). API key in Secrets Manager `prod/payments/orbitpay-api-key`, rotated quarterly.
- **TextBeam** (SMS). Rate limit 50 messages/second per account; returns HTTP 429 when exceeded.
- **StockPilot** (warehouse system) API token in `prod/catalog/stockpilot-token`, expires every 180 days.

## 8. Incident catalog (postmortems)
| Doc | Incident | Date | Sev | Duration | One-line cause | Key facts |
|---|---|---|---|---|---|---|
| PM-01 | INC-2026-003 | 2026-01-23 | SEV1 | 47 min | Wildcard cert `edge-tls-wildcard` expired | Renewal failing since 2025-12-26: Route53 IAM permission for DNS-01 removed in a Terraform clean-up PR. The 14-day ticket alert went to disbanded channel `#team-edge-legacy`. ~18,400 failed checkout attempts. Fixed by restoring IAM permission + `cmctl renew`. Actions REL-201 (route cert alerts to platform-primary), REL-202 (page at < 3d), REL-203 (IAM policy test in CI). |
| PM-02 | INC-2026-007 | 2026-02-14 | SEV1 | 38 min | PayNimbus regional outage (`PN-503`/`PN-504`) | Card auth success fell to 61%. Failover via `ks.payments.psp_failover` took 23 min because the OrbitPay API key had expired (quarterly rotation missed). Actions REL-233 (synthetic OrbitPay auth check every 5 min), REL-234 (monthly failover drill), REL-235 (auto-failover when PN-5xx > 20% for 3 min, in progress). |
| PM-03 | INC-2026-011 | 2026-03-09 | SEV2 | 26 min | orders-api CrashLoopBackOff after release 4.18.0 | ConfigMap `orders-api-config` key renamed `PAYMENTS_EVENTS_QUEUE` -> `PAYMENT_EVENTS_QUEUE`; startup error "Missing required property payments.events.queue". Argo CD rollback to 4.17.2. ~3,100 failed checkouts. Actions REL-251 (config schema validation in CI), REL-252 (canary with Argo Rollouts). |
| PM-04 | INC-2026-014 | 2026-04-03 | SEV2 | 94 min | courier-dispatch consumers deadlocked | Release 2.9.0 raised prefetch 20 -> 200; consumers deadlocked on a Postgres advisory lock. `courier.assign` backlog peaked at 48,000; deliveries delayed 52 min on average. Fixed: `MQ_PREFETCH=20`, restart, rollback. Actions REL-270 (alert on oldest message age > 5m), REL-271 (load test consumers). |
| PM-05 | INC-2026-018 | 2026-05-12 | SEV2 | 71 min | payments-db-ro replication lag reached 14 min | `max_standby_streaming_delay = -1` let a 40-min `finance-recon` export block replay. Paid orders showed "payment pending"; ~1,950 customer contacts. Fixed with `pg_cancel_backend`, set `max_standby_streaming_delay = 30s`, moved exports to new replica `payments-db-analytics`. Actions REL-288, REL-289. |
| PM-06 | INC-2026-021 | 2026-06-05 | SEV2 | 58 min | OpenSearch `bc-catalog-prod` RED | Reindex to `products_v7` left old index `products_v6`; one data node hit 95% flood stage, shards unassigned. Category browsing still worked. Fixed by deleting `products_v6` after checking the alias and clearing `index.blocks.read_only_allow_delete`. Actions REL-301 (delete old index step in reindex runbook), REL-302 (disk ticket alert at 80%). |
| PM-07 | INC-2026-025 | 2026-06-26 | SEV2 | 41 min | Redis `session-cache` hit maxmemory | checkout-api changed cart TTL 2h -> 7 days; `volatile-lru` evicted refresh tokens; ~210,000 users logged out. Fixed: scaled `cache.r7g.large` -> `cache.r7g.xlarge`, cart TTL set to 48h. Actions REL-318 (separate caches for carts and sessions), REL-319 (ticket alert at 80% memory). |
| PM-08 | INC-2026-029 | 2026-07-17 | SEV2 | ~6 h undetected | inventory-sync silently failing | StockPilot token expired (HTTP 401) at 09:15; the job caught the error, exited 0 and still pushed `inventory_sync_last_success_timestamp`, so InventorySyncJobFailed never fired. Detected by Customer Support. ~4,300 order lines for out-of-stock items. Actions REL-330 (exit non-zero on errors), REL-331 (new alert InventorySyncNoUpdates). |
| PM-09 | INC-2026-033 | 2026-08-11 | SEV1 | 33 min | Flyway migration V212 locked `orders` table | `CREATE INDEX` without `CONCURRENTLY` on `orders(customer_id, created_at)` blocked writes. ~9,800 failed checkouts. Fixed: stop Job `orders-db-migrate`, `pg_terminate_backend`, `flyway repair`, re-run as `CREATE INDEX CONCURRENTLY` in a non-transactional migration. Actions REL-344 (squawk migration linter in CI), REL-345 (`lock_timeout = 5s` for migrations). |
| PM-10 | INC-2026-036 | 2026-09-02 | SEV2 | 37 min | 4 `general-m6i` nodes NotReady | Debug logging left on in notification-worker filled the root volume with container logs; kubelet disk pressure, evictions cascaded. Fixed: disable debug logging, cordon/drain, root volume 50 -> 100 GiB, `containerLogMaxSize` 50Mi. Actions REL-360, REL-361. |
| PM-11 | INC-2026-040 | 2026-09-25 | SEV3 | 2 h 10 min | TextBeam HTTP 429 + retries without backoff | ~61,000 duplicate "your courier is arriving" SMS. Mitigation: `ks.notifications.sms`, purge `notify.outbound.retry`, deploy exponential backoff + idempotency key. Actions REL-377, REL-378. |
| PM-12 | INC-2026-044 | 2026-10-08 | SEV2 | 6 h 12 min blind | Alertmanager crashlooping after invalid route matcher | No alerts delivered. Dead-man's switch check `bc-prod-alertmanager` only emailed a shared inbox. Noticed by an engineer. Actions REL-390 (dead-man's switch pages PagerDuty), REL-391 (`amtool check-config` in CI). |
| PM-13 | INC-2026-047 | 2026-10-30 | SEV1 | 19 min | `pgbouncer-payments` saturated in flash sale | payments-api HPA scaled 12 -> 40 pods x app pool 20 = 800 client connections; `default_pool_size` 40; `cl_waiting` peaked above 900; card auth timeouts. Fixed: HPA maxReplicas 24, app pool 10, `default_pool_size` 80 (RDS `max_connections` 400). Actions REL-402, REL-403. |
| PM-14 | INC-2026-052 | 2026-11-18 | SEV2 | 29 min | JWT signing key activated before edge JWKS cache refreshed | auth-service signed with new key `kid=bc-2026-11` immediately; edge-gateway cached JWKS for 6 h and returned 401. Fixed: revert to `kid=bc-2026-08`, restart edge-gateway pods. New rule: publish a new key >= 24 h before activating (two-phase rotation). Actions REL-415, REL-416. |
| PM-15 | INC-2026-055 | 2026-12-04 | SEV2 | 44 min | checkout latency from slow search | Sync recommendations call to catalog-search-api; new fuzzy query (`fuzziness: AUTO` on 3 fields) pushed search p95 to 2.4 s and checkout p95 to 1.9 s. `ks.checkout.recommendations` brought checkout p95 back to 310 ms, then `ks.search.fuzzy`. Actions REL-430 (async recommendations with 150 ms timeout), REL-431 (query performance test). |

## 9. Document manifest
| doc_id | File | Title | Writer cluster |
|---|---|---|---|
| RB-01 | runbooks/RB-01-checkout-api-high-error-rate.md | CheckoutApiHighErrorRate | C1 |
| RB-02 | runbooks/RB-02-checkout-api-crashlooping.md | CheckoutApiPodCrashLooping | C1 |
| RB-03 | runbooks/RB-03-checkout-api-latency-high.md | CheckoutApiLatencyHigh | C1 |
| RB-04 | runbooks/RB-04-payments-auth-failure-rate-high.md | PaymentsAuthFailureRateHigh | C2 |
| RB-05 | runbooks/RB-05-psp-failover-procedure.md | PSP failover: PayNimbus to OrbitPay | C2 |
| RB-06 | runbooks/RB-06-postgres-replication-lag-high.md | PostgresReplicationLagHigh | C2 |
| RB-07 | runbooks/RB-07-pgbouncer-client-wait-high.md | PgBouncerClientWaitHigh (connection exhaustion) | C2 |
| RB-08 | runbooks/RB-08-orders-api-crashlooping.md | OrdersApiPodCrashLooping | C3 |
| RB-09 | runbooks/RB-09-rabbitmq-queue-backlog-high.md | RabbitMQQueueBacklogHigh | C3 |
| RB-10 | runbooks/RB-10-rabbitmq-node-down-partition.md | RabbitMQNodeDown and RabbitMQPartitionDetected | C3 |
| RB-11 | runbooks/RB-11-notification-delivery-failures.md | NotificationDeliveryFailureRateHigh | C3 |
| RB-12 | runbooks/RB-12-opensearch-cluster-red.md | OpenSearchClusterRed and OpenSearchDiskUsageHigh | C1 |
| RB-13 | runbooks/RB-13-search-latency-high.md | SearchLatencyHigh | C1 |
| RB-14 | runbooks/RB-14-inventory-sync-job-failed.md | InventorySyncJobFailed and InventorySyncNoUpdates | C3 |
| RB-15 | runbooks/RB-15-courier-assignment-delay-high.md | CourierAssignmentDelayHigh | C3 |
| RB-16 | runbooks/RB-16-edge-gateway-5xx-spike.md | EdgeGateway5xxSpike | C1 |
| RB-17 | runbooks/RB-17-certificate-expiring-soon.md | CertificateExpiringSoon | C1 |
| RB-18 | runbooks/RB-18-node-filesystem-filling-up.md | NodeFilesystemSpaceFillingUp | C4 |
| RB-19 | runbooks/RB-19-kube-node-not-ready.md | KubeNodeNotReady | C4 |
| RB-20 | runbooks/RB-20-pod-pending-too-long.md | KubePodPendingTooLong | C4 |
| RB-21 | runbooks/RB-21-redis-memory-high.md | RedisMemoryHigh | C4 |
| RB-22 | runbooks/RB-22-auth-login-failure-spike.md | AuthLoginFailureSpike | C2 |
| RB-23 | runbooks/RB-23-deployment-rollback.md | Rolling back a deployment with Argo CD | C5 |
| RB-24 | runbooks/RB-24-kill-switches.md | Using kill switches (Unleash) | C5 |
| RB-25 | runbooks/RB-25-failed-database-migration.md | Failed database migration (Flyway) | C5 |
| RB-26 | runbooks/RB-26-incident-response-and-severity.md | Incident response and severity levels | C5 |
| RB-27 | runbooks/RB-27-postmortem-process.md | Postmortem process | C5 |
| RB-28 | runbooks/RB-28-alerting-pipeline-down.md | AlertmanagerDeadMansSwitch (alerting pipeline down) | C4 |
| RB-29 | runbooks/RB-29-coredns-latency-high.md | CoreDNSLatencyHigh | C4 |
| RB-30 | runbooks/RB-30-secret-and-key-rotation.md | Rotating secrets, API keys and JWT signing keys | C2 |
| PM-01 | postmortems/PM-01-inc-2026-003-expired-wildcard-cert.md | INC-2026-003 | C1 |
| PM-02 | postmortems/PM-02-inc-2026-007-paynimbus-outage.md | INC-2026-007 | C2 |
| PM-03 | postmortems/PM-03-inc-2026-011-orders-api-config-crashloop.md | INC-2026-011 | C3 |
| PM-04 | postmortems/PM-04-inc-2026-014-courier-dispatch-backlog.md | INC-2026-014 | C3 |
| PM-05 | postmortems/PM-05-inc-2026-018-replica-lag-stale-status.md | INC-2026-018 | C2 |
| PM-06 | postmortems/PM-06-inc-2026-021-opensearch-red.md | INC-2026-021 | C1 |
| PM-07 | postmortems/PM-07-inc-2026-025-redis-evictions-logouts.md | INC-2026-025 | C4 |
| PM-08 | postmortems/PM-08-inc-2026-029-inventory-sync-silent-failure.md | INC-2026-029 | C3 |
| PM-09 | postmortems/PM-09-inc-2026-033-migration-table-lock.md | INC-2026-033 | C5 |
| PM-10 | postmortems/PM-10-inc-2026-036-nodes-not-ready-disk.md | INC-2026-036 | C4 |
| PM-11 | postmortems/PM-11-inc-2026-040-duplicate-sms.md | INC-2026-040 | C3 |
| PM-12 | postmortems/PM-12-inc-2026-044-alertmanager-blind.md | INC-2026-044 | C4 |
| PM-13 | postmortems/PM-13-inc-2026-047-pgbouncer-saturation.md | INC-2026-047 | C2 |
| PM-14 | postmortems/PM-14-inc-2026-052-jwt-key-rotation.md | INC-2026-052 | C2 |
| PM-15 | postmortems/PM-15-inc-2026-055-checkout-latency-search.md | INC-2026-055 | C1 |

Deliberately **not** in the knowledge base (used for out-of-scope evals): Kafka, Terraform state, Jenkins, Datadog,
GCP/Azure, mobile app releases, HR/finance policies, any service not listed in section 3.

## 10. Document templates

### Runbook
```markdown
---
doc_id: RB-01
title: CheckoutApiHighErrorRate
type: runbook
services: [checkout-api]
team: checkout
alerts: [CheckoutApiHighErrorRate]
related: [RB-16, RB-23]
last_reviewed: 2026-11-02
---
# CheckoutApiHighErrorRate

## Overview
## Alert            <- PromQL in a code block, threshold, `for`, severity label, where it routes
## Impact
## Diagnosis        <- numbered steps, real-looking commands in code blocks, Grafana dashboard names
## Mitigation       <- ordered options, safest first
## Escalation
## Related
```
Procedures (RB-05, RB-23..RB-27, RB-30) have `alerts: []` and may replace "Alert" with "When to use".

### Postmortem
```markdown
---
doc_id: PM-01
title: "INC-2026-003: Checkout outage caused by an expired wildcard TLS certificate"
type: postmortem
incident_id: INC-2026-003
incident_date: 2026-01-23
severity: SEV1
duration_minutes: 47
services: [edge-gateway, checkout-api]
team: platform
alerts: [CertificateExpiringSoon, EdgeGateway5xxSpike]
related: [RB-17, RB-16]
---
# INC-2026-003: Checkout outage caused by an expired wildcard TLS certificate

## Summary          <- 1-2 prose paragraphs
## Impact
## Timeline (UTC)   <- bullet list "HH:MM - event"
## Root cause       <- prose paragraphs
## Detection
## Resolution and recovery
## What went well
## What went poorly
## Action items     <- table: ID | Action | Owner | Due | Status
## Lessons learned  <- prose paragraph
```
