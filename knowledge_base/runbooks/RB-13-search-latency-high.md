---
doc_id: RB-13
title: SearchLatencyHigh
type: runbook
services: [catalog-search-api]
team: discovery
alerts: [SearchLatencyHigh]
related: [PM-15, RB-03, RB-12, RB-24, RB-23]
last_reviewed: 2026-12-09
---
# SearchLatencyHigh

## Overview
catalog-search-api (Python/FastAPI, namespace `catalog`, Discovery team) is slow. Its latency is almost always OpenSearch query time on `bc-catalog-prod`, so the questions are: did the cost per query go up (new query shape, fuzzy matching), did traffic go up (Fresh Friday), or is the cluster unhealthy?

Slow search also slows checkout, because checkout-api calls catalog-search-api synchronously for recommendations (RB-03).

## Alert
```promql
histogram_quantile(0.95,
  sum by (le) (rate(http_request_duration_seconds_bucket{namespace="catalog", service="catalog-search-api"}[5m]))
) > 0.8
```
- p95 above 800 ms, `for: 10m`.
- `severity=page`, PagerDuty `discovery-primary`.

## Impact
Slow search results and autocomplete; normal p95 is about 180 ms. If CheckoutApiLatencyHigh fires at the same time, checkout is affected too: ask `checkout-primary` to apply RB-03 step 1.

## Diagnosis
1. Grafana **Search / Catalog Search API**, panels "p95 by endpoint" and "Requests/s". Did traffic rise, or did latency rise at the same traffic?
2. Recent release? `argocd app history catalog-search-api-prod`. A change to query building is the first suspect.
3. Cluster health from the `os-toolbox` pod (see RB-12): `curl -s "$OS/_cluster/health?pretty"`. If RED, switch to RB-12.
4. Search thread pool saturation:
   ```bash
   curl -s "$OS/_cat/thread_pool/search?v&h=node_name,active,queue,rejected"
   ```
   A growing `queue` or a rising `rejected` count means OpenSearch cannot keep up. Grafana **OpenSearch / bc-catalog-prod** shows "Search thread pool queue" and "CPU % by node".
5. Find what is expensive:
   ```bash
   curl -s "$OS/_nodes/hot_threads?threads=3"
   ```
   Also read the search slow log (`index.search.slowlog.threshold.query.warn: 1s` on `products_v7`) in Loki: `{namespace="catalog", app="opensearch-slowlog"}`. Fuzzy queries show up as `FuzzyQuery` and automaton building in hot threads.

## Mitigation
1. **Fuzzy matching is expensive**: enable the kill switch `ks.search.fuzzy` in Unleash (`flags.bc.internal`, environment `production`; see RB-24). Search falls back to exact and prefix matching; typo tolerance is lost but results stay usable. This fixed search in INC-2026-055 (PM-15).
2. **Checkout is slow too**: ask `checkout-primary` to enable `ks.checkout.recommendations`. That protects checkout but does not fix search.
3. **A release caused it**: roll back `catalog-search-api-prod` per RB-23.
4. **API pods are CPU-bound** (OpenSearch is fine, pod CPU near its limit): raise the HPA minimum:
   ```bash
   kubectl -n catalog patch hpa catalog-search-api -p '{"spec":{"minReplicas":12}}'
   ```
5. **The cluster is undersized**: ask `data-primary` about scaling the domain. A blue/green change takes 30-60 minutes, so it is not a quick fix.

Once REL-431 ships, query changes must pass a query performance test before release.

## Escalation
`discovery-primary` -> secondary after 10 minutes -> engineering manager after 20 minutes. OpenSearch infrastructure: `data-primary`. Questions in `#team-discovery`.

## Related
PM-15 (INC-2026-055), RB-03 CheckoutApiLatencyHigh, RB-12 OpenSearchClusterRed, RB-24 kill switches, RB-23 rollback.
