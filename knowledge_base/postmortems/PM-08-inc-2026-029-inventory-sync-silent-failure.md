---
doc_id: PM-08
title: "INC-2026-029: inventory-sync failed silently for 6 hours after the StockPilot token expired"
type: postmortem
incident_id: INC-2026-029
incident_date: 2026-07-17
severity: SEV2
duration_minutes: 400
services: [inventory-sync, catalog-search-api]
team: discovery
alerts: [InventorySyncJobFailed, InventorySyncNoUpdates]
related: [RB-14, RB-30, RB-12]
---
# INC-2026-029: inventory-sync failed silently for 6 hours after the StockPilot token expired

## Summary
On Friday 2026-07-17 the API token that inventory-sync uses for the StockPilot warehouse system expired at 09:15. From that run on, every call to StockPilot returned HTTP 401. The job caught the error, updated nothing, still pushed `inventory_sync_last_success_timestamp` and exited 0. InventorySyncJobFailed therefore never fired, and stock levels in `orders-db.inventory` and the search index stayed frozen at their 09:00 values.

Nobody noticed for almost 6 hours. Customer Support detected the problem from a rise in contacts about missing items, and the Discovery on-call fixed it in 50 minutes by issuing a new token and running the sync manually. About 4,300 order lines were placed for items that were already out of stock.

## Impact
- About 4,300 order lines for out-of-stock items, substituted or refunded at picking.
- Customer contacts about missing items were roughly three times normal in the afternoon.
- Search and product pages showed sold-out products as available from 09:15 to 15:40.

## Timeline (UTC)
- 09:00 - Last good inventory-sync run.
- 09:15 - StockPilot token expires. The run logs `WARNING stockpilot fetch failed: 401 Unauthorized`, updates 0 items, pushes the success timestamp and exits 0.
- 09:30 to 15:00 - The same happens on every 15-minute run. No alert fires.
- 11:30 - First customer contacts about missing items.
- 14:40 - Customer Support sees contacts at three times normal and raises it in `#cs-escalations`.
- 15:05 - CS lead posts in `#incidents`; `discovery-primary` is paged manually.
- 15:12 - On-call finds the 401 in `kubectl -n catalog logs job/<job-name>`. Grafana "Catalog / Inventory Sync" shows "Items updated per run" flat at 0 since 09:15.
- 15:15 - SEV2 declared with `/incident new`; channel `#inc-20260717-inventory-stale`.
- 15:28 - New token created in the StockPilot partner portal and stored in `prod/catalog/stockpilot-token`; ExternalSecret `stockpilot-token` force-synced.
- 15:31 - Manual run with `kubectl -n catalog create job --from=cronjob/inventory-sync inventory-sync-manual-1784302260`; it updates 38,412 items.
- 15:40 - Search index reflects current stock.
- 15:55 - Scheduled run succeeds. Incident mitigated, five minutes before the Fresh Friday peak.

## Root cause
The StockPilot API token expires every 180 days. The previous token was created on 2026-01-18, so it expired on 2026-07-17 at 09:15. Its renewal depended on a reminder in one engineer's personal calendar, and that engineer had moved to another team in May. Nothing in our alerting or secret tooling knew when the token would expire.

The expiry alone would have been a short, noisy incident. It became a silent one because of how inventory-sync handled errors. The StockPilot fetch was wrapped in a broad exception handler that logged a warning and returned an empty list. The rest of the job then processed zero items, pushed both `inventory_sync_items_updated` and `inventory_sync_last_success_timestamp` in a `finally` block, and exited 0. InventorySyncJobFailed fires only when no successful run is recorded for 45 minutes, so from the monitoring side every run looked healthy. Kubernetes also reported every Job as Completed.

## Detection
Detection failed. The problem was found by Customer Support almost 6 hours after it started, not by monitoring. An alert on zero updated items would have paged at about 09:46, after two empty runs.

## Resolution and recovery
Once the 401 was visible, the fix was routine: create a new token, store it in Secrets Manager, force the ExternalSecret sync and start a run from the CronJob instead of waiting for the schedule. The manual run caught up all stock changes in one pass. Customer Support handled the affected orders as substitutions or refunds.

## What went well
- The fix took 50 minutes from the first page.
- Recovery was done before the Fresh Friday peak at 16:00.

## What went poorly
- A failed run reported success in both its exit code and its metrics.
- Token expiry was tracked in a personal calendar.
- The incident was detected by customers, not by monitoring.

## Action items
| ID | Action | Owner | Due | Status |
|---|---|---|---|---|
| REL-330 | inventory-sync exits non-zero on any StockPilot or database error; push the success timestamp only after a real success | Discovery | 2026-07-31 | Done |
| REL-331 | New alert InventorySyncNoUpdates: `inventory_sync_items_updated == 0` for 2 consecutive runs | Discovery | 2026-07-24 | Done |
| REL-332 | Ticket alert 14 days before the StockPilot token expires | Discovery | 2026-08-28 | Done |

## Lessons learned
A job that hides its own errors defeats every alert built on top of it. Our only alert measured whether the job said it succeeded, not whether it did useful work, so a run that changed nothing looked exactly like a healthy one. We now alert on the outcome (items actually updated) as well as on the job's own success signal, and we let failures fail loudly. The second lesson is that expiring credentials need an owner and an alert, not a personal reminder: anything that expires on a fixed schedule will eventually be forgotten.
