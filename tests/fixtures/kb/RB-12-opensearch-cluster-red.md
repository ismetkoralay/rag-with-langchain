---
doc_id: RB-12
title: OpenSearchClusterRed and OpenSearchDiskUsageHigh
type: runbook
services: [catalog-search-api]
team: data
alerts: [OpenSearchClusterRed, OpenSearchDiskUsageHigh]
related: [PM-06, RB-13, RB-14]
last_reviewed: 2026-07-14
---
# OpenSearchClusterRed and OpenSearchDiskUsageHigh

## Overview
Amazon OpenSearch domain `bc-catalog-prod` (3 data nodes, `r6g.large.search`) backs catalog-search-api. The alias `products` points to `products_v7`. Disk watermarks:
- low 85%: no new shards are allocated to the node;
- high 90%: shards are moved away from the node;
- flood_stage 95%: every index with a shard on the node becomes read-only (`index.blocks.read_only_allow_delete`).

RED means at least one primary shard is unassigned, so searches that touch it fail. At Brightcart the usual path to RED is disk, see PM-06 (INC-2026-021).

## Alert
Metrics come from the `opensearch-exporter` deployment in namespace `catalog`.
```promql
# OpenSearchClusterRed
elasticsearch_cluster_health_status{cluster="bc-catalog-prod", color="red"} == 1
# OpenSearchDiskUsageHigh
1 - (elasticsearch_filesystem_data_available_bytes{cluster="bc-catalog-prod"}
     / elasticsearch_filesystem_data_size_bytes{cluster="bc-catalog-prod"}) > 0.80
```
- OpenSearchClusterRed: `for: 1m`, `severity=page`, PagerDuty `data-primary`.
- OpenSearchDiskUsageHigh: any data node above 80%, `severity=ticket`, posted to `#data-alerts`. Added after INC-2026-021 (REL-302) to give time to act before the 85% low watermark.

## Impact
- RED: product search returns HTTP 503, because catalog-search-api sets `allow_partial_search_results=false` for search. Category pages accept partial results and usually keep working. Search down is SEV2.
- Disk ticket: no impact yet; handle it the same business day.

## Diagnosis
Run the commands from the toolbox pod, which has `$OS` set to `https://opensearch-catalog.bc.internal` and credentials loaded:
```bash
kubectl -n catalog exec -it deploy/os-toolbox -- bash
```
1. Cluster state (`status`, `unassigned_shards`): `curl -s "$OS/_cluster/health?pretty"`
2. Disk per node: `curl -s "$OS/_cat/allocation?v&s=disk.percent:desc"`
3. Why shards are unassigned:
   ```bash
   curl -s "$OS/_cat/shards?v&h=index,shard,prirep,state,unassigned.reason" | grep UNASSIGNED
   curl -s "$OS/_cluster/allocation/explain?pretty"
   ```
   A message such as `the node is above the high watermark cluster setting` means disk.
4. Largest indices and where the alias points:
   ```bash
   curl -s "$OS/_cat/indices?v&s=store.size:desc" | head
   curl -s "$OS/_cat/aliases/products?v"
   ```
   An old `products_v*` index that the alias does not point to is the usual culprit after a reindex.
5. Grafana **OpenSearch / bc-catalog-prod**, panels "Disk used % by node" and "Unassigned shards".

## Mitigation
1. **Free disk by deleting an orphaned index.** First confirm the `products` alias does not point to it, and agree with `discovery-primary` in the incident channel. Then:
   ```bash
   curl -s -X DELETE "$OS/products_v6"
   ```
   Never delete the index the `products` alias points to.
2. **Clear the read-only block**, which can stay in place after disk drops:
   ```bash
   curl -s -X PUT "$OS/_all/_settings" -H 'Content-Type: application/json' \
     -d '{"index.blocks.read_only_allow_delete": null}'
   ```
3. **Retry failed allocations**: `curl -s -X POST "$OS/_cluster/reroute?retry_failed=true"`, then watch `_cluster/health` go RED -> YELLOW -> GREEN.
4. If nothing can be deleted, ask `data-primary` to increase the EBS volume size per node in the AWS console. It works online but can take 30 minutes or more.
5. RED without disk pressure (a node was lost): the managed service replaces the node; follow progress with `curl -s "$OS/_cat/recovery?active_only=true&v"`.

## After a reindex
Since INC-2026-021 the Discovery reindex procedure ends with this step (REL-301): verify that `products` points to the new index, wait 24 hours, then delete the old index. Before starting a reindex, check that the cluster has room for a full second copy of the index, replicas included.

## Escalation
`data-primary` owns the domain; `discovery-primary` owns the indices and catalog-search-api. Questions in `#team-data` or `#team-discovery`.

## Related
PM-06 (INC-2026-021), RB-13 SearchLatencyHigh, RB-14 (inventory-sync writes to the index).
