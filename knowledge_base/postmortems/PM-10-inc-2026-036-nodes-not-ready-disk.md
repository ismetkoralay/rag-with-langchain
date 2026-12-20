---
doc_id: PM-10
title: "INC-2026-036: Four general-m6i nodes NotReady after debug logs filled their root volumes"
type: postmortem
incident_id: INC-2026-036
incident_date: 2026-09-02
severity: SEV2
duration_minutes: 37
services: [notification-worker, checkout-api, kubernetes-nodes]
team: platform
alerts: [NodeFilesystemSpaceFillingUp, KubeNodeNotReady, CheckoutApiHighErrorRate]
related: [RB-18, RB-19, RB-01, RB-11]
---
# INC-2026-036: Four general-m6i nodes NotReady after debug logs filled their root volumes

## Summary
On Wednesday 2026-09-02, four nodes in the `general-m6i` node group of `bc-prod-euc1` went NotReady between 09:09 and 09:26 UTC. Debug logging had been enabled in notification-worker the previous afternoon and never switched off. Its container logs filled the 50 GiB root volumes of the nodes it ran on. Each node under disk pressure evicted its pods. The noisy pods were rescheduled onto other nodes and filled those as well.

checkout-api lost capacity and returned errors for about 25 minutes. The incident lasted 37 minutes. We fixed it by:
- disabling debug logging
- cordoning and draining the nodes
- moving the node groups to 100 GiB root volumes with `containerLogMaxSize: 50Mi`

## Impact
- checkout-api fell to 11 of 18 ready pods. Its 5xx ratio peaked at 3.4%, causing about 2,600 failed checkout attempts.
- Order confirmation SMS and email were delayed by up to 22 minutes.

## Timeline (UTC)
- 2026-09-01 15:20 - A Delivery engineer sets `LOG_LEVEL: debug` for notification-worker in `brightcart/deploy-charts` to investigate missing TextBeam delivery receipts. It was meant to last an hour.
- 2026-09-02 05:52 - NodeFilesystemSpaceFillingUp, ticket severity at the time, fires for `ip-10-40-12-87` in `#platform-alerts`. It fires for three more nodes before 08:30. No one acts on it.
- 09:02 - `ip-10-40-12-87` reports `DiskPressure`. The kubelet evicts notification-worker pods first, and they reschedule onto other nodes.
- 09:09 - Its root volume reaches 100%. The node reports `PLEG is not healthy` and goes NotReady.
- 09:14 - KubeNodeNotReady pages `platform-primary`.
- 09:17 - `du` on `/var/log/pods` shows `delivery_notification-worker-*` directories at about 9.8 GiB each.
- 09:19 - Nodes `ip-10-40-21-140` and `ip-10-40-33-9` go NotReady.
- 09:21 - CheckoutApiHighErrorRate pages `checkout-primary`.
- 09:22 - SEV2 declared; channel `#inc-20260902-nodes-disk-full`.
- 09:24 - Delivery reverts `LOG_LEVEL` to `info`, and Argo CD syncs `notification-worker-prod`.
- 09:26 - The fourth node, `ip-10-40-14-201`, goes NotReady.
- 09:27 - Platform cordons and drains all four nodes with `kubectl drain <node> --ignore-daemonsets --delete-emptydir-data --force --timeout=5m`.
- 09:38 - Replacement nodes from cluster-autoscaler are Ready.
- 09:46 - checkout-api has 18/18 pods ready and 5xx below 0.3%. Incident mitigated.
- 15:40 - A new launch template is rolled out to `general-m6i`: 100 GiB root volume, `containerLogMaxSize: 50Mi`. `spot-c6i` followed the next day.

## Root cause
At debug level, notification-worker logged full SMS and email payloads and HTTP response bodies. That came to about 13 MB per minute per pod overnight, and more once morning traffic began. The setting was a temporary change with no expiry, and it stayed on for 18 hours.

The node configuration turned this into an outage. The launch template set the kubelet's `containerLogMaxSize` to `2Gi` with `containerLogMaxFiles: 5`, a leftover from before logs were shipped to Loki. That allowed up to 10 GiB of logs per container. A node running two or three notification-worker pods, with about 20 GiB already used by images, had no headroom on a 50 GiB volume. With the disk full, containerd could not write and the node went NotReady.

The kubelet's own protection then spread the failure. Disk-pressure eviction picks the pods using the most disk, so the notification-worker pods were evicted first. They were rescheduled onto healthy nodes and kept logging at the same rate there.

## Detection
The predictive disk alert fired more than three hours before the first node failed. But it was a ticket alert posted overnight to a channel nobody was reading. The page came only after a node had been NotReady for five minutes.

## Resolution and recovery
Stopping the source mattered most: no new node filled after the revert at 09:24. Draining the four nodes and letting cluster-autoscaler replace them restored capacity. With `containerLogMaxSize: 50Mi`, a container now keeps at most 250 MiB of logs locally, and the full history stays in Loki.

## What went well
- `du` on `/var/log/pods` found the culprit within minutes.
- Delivery reverted the log level immediately.

## What went poorly
- The temporary debug change had no expiry.
- An alert that predicts node failure was ticket severity and went unread.
- Log rotation limits from before Loki let one service take down whole nodes.

## Action items
| ID | Action | Owner | Due | Status |
|---|---|---|---|---|
| REL-360 | CI rejects `LOG_LEVEL: debug` in prod values unless a `debug-until` annotation within 24 h is set; a nightly job reverts expired ones | Platform with Delivery | 2026-10-15 | Done |
| REL-361 | Raise NodeFilesystemSpaceFillingUp from ticket to page (`platform-primary`) | Platform | 2026-09-09 | Done |

## Lessons learned
Temporary changes are only temporary if something makes them end. Debug logging is a production change with a real resource cost, and it needs an expiry just like a feature-flag experiment. Node-level limits are blast-radius controls: the log rotation size and the root volume size decided whether one misconfigured service stayed a single-service problem. And an alert that predicts a node failure hours in advance is only useful if someone sees it. Anything that will take a node down must page.
