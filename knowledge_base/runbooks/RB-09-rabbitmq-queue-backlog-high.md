---
doc_id: RB-09
title: RabbitMQQueueBacklogHigh
type: runbook
services: [courier-dispatch, notification-worker]
team: delivery
alerts: [RabbitMQQueueBacklogHigh]
related: [RB-15, RB-11, RB-10, RB-23, PM-04, PM-11]
last_reviewed: 2026-10-21
---
# RabbitMQQueueBacklogHigh

## Overview
This is the queue-level view of the two delivery queues on cluster `mq-prod` (namespace `messaging`): `courier.assign`, consumed by courier-dispatch, and `notify.outbound`, consumed by notification-worker. Both are quorum queues bound to the `orders` topic exchange. A backlog means messages arrive faster than consumers acknowledge them, or consumers have stopped acknowledging. For the business symptom (orders waiting for a courier) see RB-15.

## Alert
```promql
max by (queue) (rabbitmq_detailed_queue_messages_ready{namespace="messaging", queue=~"courier.assign|notify.outbound"}) > 10000
or
max by (queue) (rabbitmq_queue_oldest_message_age_seconds{queue=~"courier.assign|notify.outbound"}) > 300
```
Fires when ready messages exceed 10,000 OR the oldest message is older than 5 minutes, `for: 2m`. Label `severity=page`, routed to PagerDuty rotation `delivery-primary`.

The oldest-message-age condition was added after INC-2026-014 (REL-270). In that incident the ready count needed about 23 minutes to cross 10,000, while the oldest message was already 5 minutes old 6 minutes after consumers stopped. The age metric comes from the `mq-age-exporter` sidecar.

## Impact
- `courier.assign`: orders wait for a courier; delivery windows are missed.
- `notify.outbound`: order and "courier arriving" SMS and emails arrive late.

## Diagnosis
1. Open Grafana dashboard "Messaging / RabbitMQ Queues". Compare panels "Ready vs Unacked", "Publish rate vs Ack rate", "Consumers" and "Oldest message age" for the queue.
2. Get the live numbers from the broker:
   ```bash
   kubectl -n messaging exec mq-prod-server-0 -- rabbitmqctl list_queues name messages_ready messages_unacknowledged consumers
   kubectl -n messaging exec mq-prod-server-0 -- rabbitmqctl list_consumers queue_name channel_pid prefetch_count
   ```
3. Read the pattern:
   - Ack rate near zero, unacked equals consumers x prefetch -> consumers are stuck holding messages (the INC-2026-014 pattern).
   - Consumers = 0 -> consumer pods are down or cannot connect.
   - Publish rate far above normal, ack rate normal -> load spike (Fresh Friday); scale out.
4. Check the consumers and their prefetch. courier-dispatch reads it from env `MQ_PREFETCH`; it must be 20.
   ```bash
   kubectl -n delivery get deploy courier-dispatch notification-worker
   kubectl -n delivery get deploy courier-dispatch -o jsonpath='{.spec.template.spec.containers[0].env[?(@.name=="MQ_PREFETCH")].value}'
   kubectl -n delivery logs deploy/courier-dispatch --since=15m | grep -iE "advisory lock|pool exhausted"
   argocd app history courier-dispatch-prod | tail -3
   ```
5. For `notify.outbound`, check `notify.outbound.retry` as well. A growing retry queue usually means TextBeam is returning HTTP 429; continue in RB-11.
6. Check broker health: `rabbitmq-diagnostics alarms`. A memory or disk alarm blocks publishers. A missing node is RB-10.

## Mitigation
1. **Recent consumer deploy**: roll back `courier-dispatch-prod` or `notification-worker-prod` with Argo CD (RB-23).
2. **Stuck consumers**: restart them. Unacked messages go back to the queue when channels close.
   ```bash
   kubectl -n delivery rollout restart deployment/courier-dispatch
   ```
   If they stall again within minutes, the cause is in the code or config (prefetch), not load. Set `MQ_PREFETCH=20` before restarting again.
3. **Load spike**: scale courier-dispatch from its normal 6 replicas up to 12:
   ```bash
   kubectl -n delivery scale deployment/courier-dispatch --replicas=12
   ```
   Do not scale notification-worker for SMS backlogs; all workers share the TextBeam limit of 50 messages/second.
4. Never purge `courier.assign` or `notify.outbound`; they contain real orders and first-attempt notifications. Purging `notify.outbound.retry` is only allowed as described in RB-11.

## Escalation
- Primary: `delivery-primary`. Broker problems (alarms, nodes, partitions): `data-primary`.
- If orders wait more than 15 minutes for a courier, declare SEV2 with `/incident new`.
- Team channel: `#team-delivery`.

## Related
- RB-15 CourierAssignmentDelayHigh
- RB-11 NotificationDeliveryFailureRateHigh
- RB-10 RabbitMQNodeDown and RabbitMQPartitionDetected
- RB-23 Rolling back a deployment with Argo CD
- PM-04 INC-2026-014, PM-11 INC-2026-040
