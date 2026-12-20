---
doc_id: RB-03
title: CheckoutApiLatencyHigh
type: runbook
services: [checkout-api, catalog-search-api]
team: checkout
alerts: [CheckoutApiLatencyHigh]
related: [PM-15, RB-13, RB-24, RB-01, RB-04, RB-07, RB-21, RB-23]
last_reviewed: 2026-12-09
---
# CheckoutApiLatencyHigh

## Overview
checkout-api p95 latency is above its 400 ms SLO target. checkout-api is rarely slow on its own; it is usually waiting on a dependency: payments-api, orders-api, Redis `session-cache`, or the synchronous "you might have forgotten" recommendations call to catalog-search-api. Since INC-2026-055 (PM-15) the **first** check is the recommendations call.

## Alert
```promql
histogram_quantile(0.95,
  sum by (le) (rate(http_server_request_duration_seconds_bucket{namespace="checkout", service="checkout-api"}[5m]))
) > 0.4
```
- p95 above 400 ms, `for: 10m`.
- `severity=page`, routed to PagerDuty `checkout-primary`.

## Impact
Slow cart and checkout pages, lower conversion, more abandoned carts. Treat it as urgent during Fresh Friday (Fridays 16:00-20:00 UTC). If the 5xx ratio also goes above 2%, follow RB-01 too.

## Diagnosis
1. Open Grafana **Checkout / Dependencies**, panel "Outbound p95 by dependency". It shows p95 for `catalog-search-api`, `payments-api`, `orders-api` and `session-cache`. The dependency whose curve moved together with checkout's p95 is the cause.
2. Check whether **SearchLatencyHigh** (RB-13) is firing. If it is, the recommendations call is the likely cause: it runs on the critical path of `GET /v1/checkout/{cart_id}` with a 3 s client timeout.
3. Confirm with traces in Tempo:
   ```
   { resource.service.name = "checkout-api" && duration > 400ms }
   ```
   Look for a long `GET catalog-search-api /v1/recommendations` span.
4. If no dependency is slow, look at checkout-api itself on **Checkout / Overview**: panels "CPU throttling %" and "Go GC pause p99". Then check `argocd app history checkout-api-prod` for a recent release.

## Mitigation
1. **catalog-search-api is slow**: enable the kill switch `ks.checkout.recommendations` in Unleash (`flags.bc.internal`, environment `production`; see RB-24). Turning it on hides the widget and removes the sync call. In INC-2026-055 it brought checkout p95 from 1.9 s back to 310 ms within about 4 minutes. Then hand search over to `discovery-primary` (RB-13). Turn the kill switch off only after search p95 has been normal for 30 minutes.
2. **payments-api is slow** (often PayNimbus `PN-504` timeouts): page `payments-primary`, RB-04.
3. **orders-api is slow**: usually PgBouncer client waits, RB-07; page `orders-primary`.
4. **session-cache is slow**: page `data-primary`, RB-21.
5. **checkout-api itself** (CPU throttling, recent release): roll back per RB-23, or temporarily raise the HPA minimum:
   ```bash
   kubectl -n checkout patch hpa checkout-api -p '{"spec":{"minReplicas":12}}'
   ```

REL-430 (make recommendations asynchronous with a 150 ms timeout) will remove the synchronous dependency. Until it ships, step 1 stays the first mitigation.

## Escalation
`checkout-primary` -> secondary after 10 minutes -> engineering manager after 20 minutes. Questions in `#team-checkout`. If latency burns the SLO at more than 10x for 1 hour it is SEV2: run `/incident new`.

## Related
PM-15 (INC-2026-055), RB-13 SearchLatencyHigh, RB-24 kill switches, RB-01, RB-04, RB-07, RB-21, RB-23.
