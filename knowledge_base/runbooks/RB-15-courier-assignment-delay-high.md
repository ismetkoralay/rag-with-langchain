---
doc_id: RB-15
title: CourierAssignmentDelayHigh
type: runbook
services: [courier-dispatch]
team: delivery
alerts: [CourierAssignmentDelayHigh]
related: [RB-09, RB-23, RB-24, RB-10, PM-04]
last_reviewed: 2026-10-21
---
# CourierAssignmentDelayHigh

## Overview
This alert measures the business outcome: how long a new order waits before a courier is assigned. courier-dispatch (Go, namespace `delivery`) consumes `courier.assign`, picks a courier for the order's delivery zone and records the assignment. It serializes work per zone with a Postgres advisory lock (`pg_advisory_xact_lock(zone_id)`) in the `delivery` schema of `orders-db`. A delay can come from the queue (messages not consumed), from courier-dispatch itself (slow or stuck), or from a real shortage of couriers. For the queue-level view see RB-09.

## Alert
```promql
histogram_quantile(0.90,
  sum by (le) (rate(courier_assignment_delay_seconds_bucket{namespace="delivery"}[5m]))
) > 240
```
p90 time from order created to courier assigned above 4 minutes `for: 15m`. Label `severity=page`, routed to PagerDuty rotation `delivery-primary`.

## Impact
Orders wait for a courier and delivery windows are missed. In INC-2026-014 deliveries were delayed 52 minutes on average. Delivery Operations usually notices first in `#delivery-ops` (couriers idle in the app while orders wait).

## Diagnosis
1. Rule out the queue first. On Grafana "Messaging / RabbitMQ Queues", check "Oldest message age" for `courier.assign`. If it is above 5 minutes, RabbitMQQueueBacklogHigh is probably firing too; work from RB-09.
2. If the queue is near empty but delay is high, the problem is inside courier-dispatch or courier supply. Open Grafana "Delivery / Courier Dispatch" (panels "Assignment delay p50/p90", "Unassignable orders by zone", "Available couriers by zone", "DB pool in use", "Advisory lock wait").
3. Check the pods, recent deploys and the prefetch value (must be 20):
   ```bash
   kubectl -n delivery get pods -l app.kubernetes.io/name=courier-dispatch
   argocd app history courier-dispatch-prod | tail -3
   kubectl -n delivery get deploy courier-dispatch -o jsonpath='{.spec.template.spec.containers[0].env[?(@.name=="MQ_PREFETCH")].value}'
   ```
4. Search the logs for the known failure messages:
   ```bash
   kubectl -n delivery logs deploy/courier-dispatch --since=15m | grep -E "no_courier_available|advisory lock wait|pool exhausted|context deadline exceeded"
   ```
5. Look for advisory lock waits in `orders-db`:
   ```sql
   SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND NOT granted;
   ```
   More than a handful of waiting locks, together with "DB pool in use" at 25 of 25 per pod, is the INC-2026-014 deadlock pattern.
6. If `no_courier_available` dominates and "Available couriers by zone" is near zero for some zones, this is a supply problem, not a software problem.

## Mitigation
1. **Recent courier-dispatch deploy**: roll back `courier-dispatch-prod` (RB-23). Disable auto-sync first with `argocd app set courier-dispatch-prod --sync-policy none`.
2. **Deadlock or stuck consumers**: make sure `MQ_PREFETCH=20`, then `kubectl -n delivery rollout restart deployment/courier-dispatch`. A restart alone only helps for a few minutes if prefetch is wrong.
3. **Backlog after recovery**: scale to 12 replicas to drain faster (RB-09).
4. **Courier shortage** (weather, Fresh Friday peak): tell Delivery Operations in `#delivery-ops`. With the Delivery Ops lead's approval, turn on `ks.delivery.slot_booking` (RB-24) to hide same-day delivery slots so no new same-day orders are accepted. Turn it off when p90 is back under 4 minutes.

## Escalation
- Primary: `delivery-primary`. Broker problems: `data-primary` (RB-10). Database: `data-primary`.
- p90 above 15 minutes, or same-day slots hidden: declare SEV2 with `/incident new`; an IC from `incident-commanders` joins.
- Team channel: `#team-delivery`.

## Related
- RB-09 RabbitMQQueueBacklogHigh
- RB-23 Rolling back a deployment with Argo CD
- RB-24 Using kill switches (Unleash)
- RB-10 RabbitMQNodeDown and RabbitMQPartitionDetected
- PM-04 INC-2026-014
