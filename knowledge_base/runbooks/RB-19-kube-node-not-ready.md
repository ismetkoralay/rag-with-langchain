---
doc_id: RB-19
title: KubeNodeNotReady
type: runbook
services: [kubernetes-nodes]
team: platform
alerts: [KubeNodeNotReady]
related: [RB-18, RB-20, RB-26, PM-10]
last_reviewed: 2026-09-16
---
# KubeNodeNotReady

## Overview
A node in `bc-prod-euc1` has reported NotReady, or stopped reporting at all, for more than 5 minutes. The cause is almost always one of four things:
- a spot interruption on `spot-c6i`
- a full root disk (RB-18)
- a hung kubelet or containerd
- a CNI or network failure

This runbook is about the node itself. If the node is Ready but is filling up, use RB-18.

## Alert
```promql
kube_node_status_condition{condition="Ready", status="true", cluster="bc-prod-euc1"} == 0
```
- `for: 5m`, label `severity=page`, routed to PagerDuty `platform-primary`.
- `runbook_url`: `https://runbooks.bc.internal/RB-19`

## Impact
Pods on the node stop being managed. After NotReady, the node lifecycle controller adds the taint `node.kubernetes.io/unreachable:NoExecute` (or `not-ready`). Pods are evicted after the default `tolerationSeconds: 300` and rescheduled elsewhere. Stateless services usually lose capacity for 5-10 minutes. On `general-m6i`, the node can host `checkout-api`, `payments-api` or one of the `mq-prod` RabbitMQ pods, so check what was running there.

## Diagnosis
1. List unhealthy nodes with their node group and zone:
   ```bash
   kubectl get nodes -L eks.amazonaws.com/nodegroup,eks.amazonaws.com/capacityType,topology.kubernetes.io/zone | grep -v ' Ready '
   ```
   - Several `spot-c6i` nodes at once usually means spot interruptions.
   - Several `general-m6i` nodes at once usually means disk, CNI or an AZ problem.
2. Read the Ready condition message:
   ```bash
   kubectl describe node <node> | sed -n '/Conditions:/,/Addresses:/p'
   ```
   | Message | Likely cause |
   |---|---|
   | `Kubelet stopped posting node status` | instance gone, kubelet dead, or network |
   | `PLEG is not healthy` / `container runtime is down` | containerd hung, often because the disk is full |
   | `DiskPressure=True` | go to RB-18 |
   | `container runtime network not ready: cni plugin not initialized` | VPC CNI (`aws-node`) |
3. Check for a spot interruption. The interruption notices are posted to `#platform-alerts` by the EventBridge rule `bc-prod-spot-interruptions`. To check one instance:
   ```bash
   aws ec2 describe-instances --instance-ids <instance-id> --query 'Reservations[].Instances[].[State.Name,StateReason.Message]'
   ```
   `Server.SpotInstanceTermination` confirms an interruption.
4. If the instance is running, open a shell with `aws ssm start-session --target <instance-id>` and check:
   ```bash
   sudo systemctl status kubelet containerd
   sudo journalctl -u kubelet --since "30 min ago" | grep -Ei 'error|pleg|evict|no space' | tail -30
   sudo df -h /
   ```
5. CNI:
   ```bash
   kubectl -n kube-system get pods -l k8s-app=aws-node -o wide | grep <node>
   kubectl -n kube-system logs <aws-node-pod> -c aws-node --tail=50
   ```
   Look for `failed to assign an IP address` (subnet exhaustion) or IPAMD errors.
6. Grafana **"Kubernetes / Nodes"**, panel **"Node conditions"**, shows whether other nodes are drifting the same way.

## Mitigation
1. **Spot interruption on `spot-c6i`:** usually nothing to fix. Only stateless workers run there. Confirm that a replacement node joins and the pods schedule. If they stay Pending, go to RB-20.
2. **Disk full:** follow RB-18, starting with the workload that is writing the logs.
3. **Hung kubelet or containerd** (instance healthy, disk fine):
   ```bash
   sudo systemctl restart containerd && sudo systemctl restart kubelet
   ```
4. **Otherwise, replace the node:**
   ```bash
   kubectl cordon <node>
   kubectl drain <node> --ignore-daemonsets --delete-emptydir-data --force --timeout=5m
   aws ec2 terminate-instances --instance-ids <instance-id>
   kubectl delete node <node>   # only if the Node object lingers after termination
   ```
   Pods stuck in `Terminating` on an unreachable node are released when the Node object is deleted.
5. **Several `general-m6i` nodes in one AZ:** check the AWS Health Dashboard for `eu-central-1` before replacing nodes in bulk.

## Escalation
- Owner: `platform-primary`. Escalation follows the standard paging policy (secondary after 10 min).
- Two or more `general-m6i` nodes NotReady, or any customer-facing alert at the same time: declare an incident with `/incident new` and follow RB-26. INC-2026-036 (PM-10) was a SEV2 with 4 nodes down.

## Related
- RB-18 NodeFilesystemSpaceFillingUp
- RB-20 KubePodPendingTooLong
- RB-26 Incident response and severity levels
- PM-10 INC-2026-036
