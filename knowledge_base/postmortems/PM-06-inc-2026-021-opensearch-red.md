---
doc_id: PM-06
title: "INC-2026-021: Product search down after OpenSearch bc-catalog-prod went RED"
type: postmortem
incident_id: INC-2026-021
incident_date: 2026-06-05
severity: SEV2
duration_minutes: 58
services: [catalog-search-api, inventory-sync]
team: discovery
alerts: [OpenSearchClusterRed, EdgeGateway5xxSpike]
related: [RB-12, RB-13, RB-16]
---
# INC-2026-021: Product search down after OpenSearch bc-catalog-prod went RED

## Summary
On Friday 2026-06-05, in the middle of the Fresh Friday peak, the OpenSearch domain `bc-catalog-prod` went RED at 17:03 UTC and product search returned HTTP 503 for 58 minutes. Category browsing kept working, with some products missing.

Three days earlier the Discovery team had reindexed the catalog from `products_v6` into `products_v7` and switched the `products` alias, but left the old index (about 190 GiB) in place. Under peak load the data node `bc-catalog-prod-data-2` reached the 95% flood-stage watermark and two primary shards of `products_v7` became unassigned. We recovered by confirming the alias, deleting `products_v6`, clearing the read-only block and retrying allocation.

## Impact
- Product search and autocomplete (`/v1/search`) returned HTTP 503 from 17:03 to 18:01, about 410,000 failed requests.
- Add-to-cart from search results fell by about 70% compared with the previous Friday; total orders for the hour were 9% lower.
- Category pages (`/v1/categories/{id}/products`) kept working: that endpoint accepts partial results from the healthy shards.
- inventory-sync index updates failed with `cluster_block_exception` from 16:58 and caught up with the 18:15 run. No data was lost.

## Timeline (UTC)
- 2026-06-02 10:15 - reindex from `products_v6` to `products_v7` (new analyzer for German compound words) starts.
- 2026-06-02 13:40 - alias `products` switched to `products_v7`. `products_v6` (about 190 GiB including replicas) is kept "for rollback" with no deletion date. Node disk usage rises from about 58% to 79-86%.
- 2026-06-05 16:31 - `data-2` passes the 90% high watermark. The replicas of shards 2 and 5 of `products_v7` fail and cannot be reallocated. Cluster YELLOW, which has no alert.
- 16:58 - `data-2` reaches 95% flood stage; `index.blocks.read_only_allow_delete` is applied and inventory-sync writes start failing.
- 17:03 - a segment merge on `data-2` fails with a disk-full error and fails primaries 2 and 5. With no replicas left, the cluster goes RED and search returns 503.
- 17:04 - OpenSearchClusterRed pages `data-primary`.
- 17:09 - EdgeGateway5xxSpike pages `platform-primary`; edge logs show 503s from upstream `catalog-search-api` with no response flag, so Platform hands over.
- 17:11 - IC declares SEV2; `/incident new` creates `#inc-20260605-opensearch-red`.
- 17:16 - `_cluster/allocation/explain` reports the disk watermark; `_cat/allocation` shows `data-2` at 95%, `data-1` at 87%, `data-3` at 88%.
- 17:24 - `_cat/indices` shows `products_v6` as the largest index. Status page updated at 17:31.
- 17:36 - Discovery confirms with `_cat/aliases/products` that the alias points to `products_v7`; the IC approves the deletion (Fresh Friday freeze).
- 17:38 - `DELETE /products_v6`; `data-2` drops to 66%.
- 17:41 - `index.blocks.read_only_allow_delete` cleared on `_all`; `_cluster/reroute?retry_failed=true`.
- 18:01 - both primaries started from their on-disk copies; cluster YELLOW and search errors stop. Impact ends.
- 18:24 - replicas recovered; cluster GREEN.

## Root cause
The reindex procedure ended at the alias switch. Keeping `products_v6` for a quick rollback was reasonable, but nobody owned deleting it, and nobody checked whether the cluster had room for two full copies of the catalog. The extra 190 GiB took the nodes to the edge of the 85% low watermark, and `data-2` held more shards than the others, so it crossed each threshold first.

On Friday, write load from inventory-sync and segment merges pushed `data-2` over 90%. Two replica copies that failed could not be rebuilt, because every node was above the low watermark, so the cluster sat YELLOW for half an hour with no alert. When `data-2` hit 95% and a merge failed, those two shards had no healthy copy left and the cluster turned RED. catalog-search-api does not accept partial results for search, so every search request failed.

## Detection
OpenSearchClusterRed paged within a minute of RED. The three days before were invisible: no disk alert existed below the watermarks, and YELLOW had no alert.

## Resolution and recovery
After checking the alias, we deleted `products_v6`, cleared the read-only block and retried failed allocations. The two failed primaries started from their on-disk copies, so no reindex was needed.

## What went well
- The allocation explain API pointed straight at disk.
- Category browsing degraded gracefully, so customers could still shop.

## What went poorly
- No owner or date for deleting the old index.
- No disk alert before the watermarks, and no YELLOW alert.

## Action items
| ID | Action | Owner | Due | Status |
|---|---|---|---|---|
| REL-301 | Add a final step to the reindex runbook: verify the alias, wait 24 h, delete the old index; check disk headroom before starting | Discovery | 2026-06-19 | Done |
| REL-302 | Add OpenSearchDiskUsageHigh ticket alert when any data node is above 80% disk | Data | 2026-06-19 | Done |

## Lessons learned
A migration is not finished when the new thing works; it is finished when the old thing is gone. The reindex looked successful for three days because the cost of the leftover index only showed up under peak load. Disk watermarks are hard limits that turn a capacity problem into an outage, so we need warnings well below them and a habit of checking headroom before any operation that doubles data. Partial results on category pages showed the value of graceful degradation.
