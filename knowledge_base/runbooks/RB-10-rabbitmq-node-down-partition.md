---
doc_id: RB-10
title: RabbitMQNodeDown and RabbitMQPartitionDetected
type: runbook
services: [orders-api, courier-dispatch, notification-worker]
team: data
alerts: [RabbitMQNodeDown, RabbitMQPartitionDetected]
related: [RB-09, RB-19, RB-08, RB-15]
last_reviewed: 2026-09-30
---
# RabbitMQNodeDown and RabbitMQPartitionDetected

## Overview
`mq-prod` is a 3-node RabbitMQ cluster in namespace `messaging`, managed by the RabbitMQ cluster operator (StatefulSet `mq-prod-server`, pods `mq-prod-server-0` to `-2`). All queues are quorum queues with 3 replicas, so the cluster keeps working with one node lost but stops when two are lost. Partition handling is set to `pause_minority`: a node that cannot see the majority pauses itself instead of accepting writes.

## Alert
```promql
# RabbitMQNodeDown
count(rabbitmq_identity_info{namespace="messaging", rabbitmq_cluster="mq-prod"}) < 3
# RabbitMQPartitionDetected
max(rabbitmq_cluster_partitions{rabbitmq_cluster="mq-prod"}) > 0
```
RabbitMQNodeDown uses `for: 2m`; RabbitMQPartitionDetected fires immediately (`for: 0m`). The partition metric is exported by `mq-health-exporter`, which runs `rabbitmq-diagnostics cluster_status` every 30 s. Both have `severity=page` and route to PagerDuty rotation `data-primary`.

## Impact
- One node down: no customer impact, but no redundancy left. Leaders of quorum queues move to the remaining nodes.
- Two nodes down or a partition: quorum lost. orders-api cannot publish to the `orders` exchange, `courier.assign` and `notify.outbound` stop moving, and `payments.events` is not delivered to orders-api.

## Diagnosis
1. Open Grafana dashboard "Messaging / RabbitMQ Cluster" (panels "Running nodes", "Erlang distribution links", "Memory used vs watermark", "Disk free").
2. Check pods and cluster state:
   ```bash
   kubectl -n messaging get pods -l app.kubernetes.io/name=mq-prod -o wide
   kubectl -n messaging get rabbitmqcluster mq-prod
   kubectl -n messaging exec mq-prod-server-0 -- rabbitmq-diagnostics cluster_status
   ```
   In `cluster_status`, compare "Disk Nodes" with "Running Nodes" and read the "Network Partitions" section.
3. Check alarms and why a pod is unhealthy:
   ```bash
   kubectl -n messaging exec mq-prod-server-0 -- rabbitmq-diagnostics alarms
   kubectl -n messaging describe pod mq-prod-server-1
   ```
   Common causes: `OOMKilled`, the Kubernetes node is NotReady (RB-19), or the PVC cannot attach because the replacement node is in another AZ.
4. Check quorum queue health:
   ```bash
   kubectl -n messaging exec mq-prod-server-0 -- rabbitmq-queues quorum_status courier.assign
   ```
   Every queue should have a leader and 3 members.

## Mitigation
1. **Before restarting any node**, run this on every node you plan to keep running:
   ```bash
   kubectl -n messaging exec mq-prod-server-0 -- rabbitmq-queues check_if_node_is_quorum_critical
   ```
   If it fails, restarting would take a queue below quorum. Stop and escalate.
2. **Node down on a NotReady Kubernetes node**: fix the node first (RB-19). The pod returns when its PVC can attach.
3. **Pod running but hung**: delete one pod and let the StatefulSet recreate it. Wait until it shows in "Running Nodes" before touching another.
   ```bash
   kubectl -n messaging delete pod mq-prod-server-1
   ```
4. **Partition**: find the paused (minority) node in `cluster_status` and restart only that pod. Never restart two nodes at the same time.
5. Never run `rabbitmqctl forget_cluster_node` or `rabbitmqctl force_boot` without approval from the data-primary lead. Both can lose messages.
6. After recovery, check consumer backlogs on "Messaging / RabbitMQ Queues" and follow RB-09 if needed.

## Escalation
- Primary: `data-primary`. Inform `delivery-primary` and `orders-primary` if quorum is lost.
- Quorum lost for more than 5 minutes: declare SEV2 with `/incident new`.
- Team channel: `#data-alerts`. Management UI: `rabbitmq.bc.internal`.

## Related
- RB-09 RabbitMQQueueBacklogHigh
- RB-19 KubeNodeNotReady
- RB-08 OrdersApiPodCrashLooping
- RB-15 CourierAssignmentDelayHigh
