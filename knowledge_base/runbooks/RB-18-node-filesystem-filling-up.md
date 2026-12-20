---
doc_id: RB-18
title: NodeFilesystemSpaceFillingUp
type: runbook
services: [kubernetes-nodes]
team: platform
alerts: [NodeFilesystemSpaceFillingUp]
related: [RB-19, RB-20, PM-10]
last_reviewed: 2026-09-16
---
# NodeFilesystemSpaceFillingUp

## Overview
Fires when the root filesystem of a node in `bc-prod-euc1` is predicted to fill up within 4 hours. Since INC-2026-036 every node in `general-m6i` and `spot-c6i` has a 100 GiB gp3 root volume (it was 50 GiB), and the kubelet rotates container logs at `containerLogMaxSize: 50Mi` with `containerLogMaxFiles: 5`. A full root volume is not just a disk problem: once it reaches 100%, containerd and the kubelet cannot write and the node goes NotReady (RB-19).

## Alert
```promql
predict_linear(node_filesystem_avail_bytes{job="node-exporter", mountpoint="/", fstype!="tmpfs"}[6h], 4 * 3600) < 0
and
node_filesystem_avail_bytes{mountpoint="/"} / node_filesystem_size_bytes{mountpoint="/"} < 0.40
```
- `for: 15m`, label `severity=page`, routed to PagerDuty `platform-primary`.
- Until INC-2026-036 this alert was `severity=ticket` and went to `#platform-alerts`, where it sat unread overnight. It was raised to page by REL-361.
- `runbook_url`: `https://runbooks.bc.internal/RB-18`

## Impact
None yet, but at 85% the kubelet starts image garbage collection and at `nodefs.available<10%` it sets `DiskPressure`, taints the node and evicts pods, starting with the pods that use the most disk. Evicted pods are rescheduled onto other nodes, so a noisy pod can spread the problem across the node group.

## Diagnosis
1. Open Grafana dashboard **"Kubernetes / Nodes"**, select the node from the alert's `instance` label and check the panel **"Root filesystem usage"**. A straight steep line usually means one pod is logging heavily. A slow staircase usually means images.
2. Check node conditions:
   ```bash
   kubectl describe node <node> | grep -A8 Conditions
   kubectl get pods -A -o wide --field-selector spec.nodeName=<node>
   ```
3. Open a shell on the node (no SSH; nodes use SSM):
   ```bash
   aws ssm start-session --target <instance-id>
   sudo df -h /
   sudo du -xh --max-depth=2 /var/log | sort -rh | head -15
   sudo du -sh /var/log/pods/* | sort -rh | head -10
   ```
   Pod log directories are named `<namespace>_<pod>_<uid>`, so the top entry names the culprit.
4. Check images and the journal:
   ```bash
   sudo crictl images | wc -l
   sudo du -sh /var/lib/containerd
   sudo journalctl --disk-usage
   ```
5. Confirm log volume in Loki (Grafana Explore):
   ```logql
   topk(5, sum by (namespace, container) (bytes_rate({cluster="bc-prod-euc1", node_name="<node>"}[5m])))
   ```
   A healthy pod writes well under 50 KB/s. In INC-2026-036 each `notification-worker` pod wrote about 13 MB/min at debug level.

## Mitigation
Safest first:
1. **Stop the source.** If one workload is logging heavily, ask its owning team to revert the change, usually `LOG_LEVEL: debug` in `brightcart/deploy-charts`, and let Argo CD sync `<service>-prod`. Check for debug logging before anything else.
2. **Free space on the node.**
   ```bash
   sudo crictl rmi --prune
   sudo journalctl --vacuum-size=500M
   ```
   Do not `rm` an active container log: the space is not freed while the file is open. Truncate it instead (`sudo truncate -s 0 <file>`). Never delete anything under `/var/lib/containerd` by hand.
3. **Replace the node.** If usage is above 90% and still climbing:
   ```bash
   kubectl cordon <node>
   kubectl drain <node> --ignore-daemonsets --delete-emptydir-data --timeout=10m
   aws ec2 terminate-instances --instance-ids <instance-id>
   ```
   The managed node group brings up a fresh node with an empty 100 GiB volume. Drain one node at a time and check that pods schedule (RB-20) before you drain the next.

## Escalation
- Owner: `platform-primary`. Pull in the owning team of the noisy workload through its PagerDuty rotation.
- If more than one node is affected or a node is already NotReady, follow RB-19 and declare an incident (`/incident new`). This is how INC-2026-036 started.

## Related
- RB-19 KubeNodeNotReady
- RB-20 KubePodPendingTooLong
- PM-10 INC-2026-036 (four `general-m6i` nodes NotReady after debug logs filled the root volumes)
