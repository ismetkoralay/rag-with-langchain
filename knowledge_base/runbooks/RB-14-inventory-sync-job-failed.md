---
doc_id: RB-14
title: InventorySyncJobFailed and InventorySyncNoUpdates
type: runbook
services: [inventory-sync, catalog-search-api]
team: discovery
alerts: [InventorySyncJobFailed, InventorySyncNoUpdates]
related: [RB-30, RB-12, PM-08]
last_reviewed: 2026-11-05
---
# InventorySyncJobFailed and InventorySyncNoUpdates

## Overview
inventory-sync is a Python CronJob in namespace `catalog` with schedule `*/15 * * * *`. Each run pulls stock levels from the StockPilot warehouse API, writes them to `orders-db.inventory` and updates the `products` index in OpenSearch. At the end it pushes `inventory_sync_last_success_timestamp` and `inventory_sync_items_updated` to the Pushgateway. The CronJob uses `concurrencyPolicy: Forbid` and `activeDeadlineSeconds: 600`.

## Alert
```promql
# InventorySyncJobFailed: no successful run for 45m (3 missed runs)
time() - inventory_sync_last_success_timestamp{job="inventory-sync"} > 2700
# InventorySyncNoUpdates: 0 items updated in 2 consecutive runs
max_over_time(inventory_sync_items_updated{job="inventory-sync"}[31m]) == 0
```
Both have `severity=page` and route to PagerDuty rotation `discovery-primary`.

InventorySyncNoUpdates was added after INC-2026-029 (REL-331). In that incident the StockPilot token had expired and every call returned HTTP 401, but the job caught the error, exited 0 and still pushed the success timestamp, so InventorySyncJobFailed never fired for about 6 hours. Since REL-330 the job exits non-zero on any StockPilot or database error, and a run that updates 0 items is treated as suspicious.

## Impact
Stock levels freeze. Customers can order items that are out of stock and see them as available in search. During INC-2026-029 about 4,300 order lines were placed for out-of-stock items.

## Diagnosis
1. Open Grafana dashboard "Catalog / Inventory Sync" (panels "Last success age", "Items updated per run", "Run duration", "StockPilot responses by status").
2. Check the CronJob and recent Jobs:
   ```bash
   kubectl -n catalog get cronjob inventory-sync
   kubectl -n catalog get jobs -l app.kubernetes.io/name=inventory-sync --sort-by=.metadata.creationTimestamp | tail -5
   ```
   `SUSPEND=True` means someone paused it. An active Job older than 10 minutes blocks new runs.
3. Read the logs of the latest Job:
   ```bash
   kubectl -n catalog logs job/<job-name> --tail=100
   ```
   - `StockPilotAuthError: 401 Unauthorized` -> token expired or revoked (step 4).
   - `429` or timeouts from `stockpilot.example` -> StockPilot side; check their status page.
   - `psycopg.OperationalError` -> `orders-db` or `pgbouncer-orders` problem.
   - `BulkIndexError` -> OpenSearch problem, see RB-12.
4. Check the token age. The StockPilot token in `prod/catalog/stockpilot-token` expires every 180 days:
   ```bash
   aws secretsmanager describe-secret --secret-id prod/catalog/stockpilot-token --query LastChangedDate
   ```

## Mitigation
1. **Expired token**: create a new token in the StockPilot partner portal, store it (RB-30) and force the sync:
   ```bash
   kubectl -n catalog annotate externalsecret stockpilot-token force-sync=$(date +%s) --overwrite
   ```
2. **Stuck Job**: delete it so the next run can start: `kubectl -n catalog delete job <job-name>`.
3. **Trigger a run manually** instead of waiting up to 15 minutes:
   ```bash
   kubectl -n catalog create job --from=cronjob/inventory-sync inventory-sync-manual-$(date +%s)
   kubectl -n catalog logs -f job/inventory-sync-manual-<suffix>
   ```
   The run is good when the log ends with `items_updated=<n>` with n > 0 and the alert resolves.
4. **Suspended CronJob**: resume it with `kubectl -n catalog patch cronjob inventory-sync -p '{"spec":{"suspend":false}}'`.
5. If stock has been stale for more than 1 hour, tell Customer Support in `#cs-escalations` so they expect substitutions.

## Escalation
- Primary: `discovery-primary`. Database: `data-primary`.
- Stock stale for more than 2 hours, or during Fresh Friday: declare SEV2 with `/incident new`.
- Team channel: `#team-discovery`.

## Related
- RB-30 Rotating secrets, API keys and JWT signing keys
- RB-12 OpenSearchClusterRed and OpenSearchDiskUsageHigh
- PM-08 INC-2026-029
