---
doc_id: RB-20
title: KubePodPendingTooLong
type: runbook
services: [kubernetes-scheduler, cluster-autoscaler]
team: platform
alerts: [KubePodPendingTooLong]
related: [RB-18, RB-19, RB-23, RB-10, RB-14]
last_reviewed: 2026-10-21
---
# KubePodPendingTooLong

## Overview
A pod in a production namespace has been Pending for more than 10 minutes. This means the scheduler cannot place it, or cluster-autoscaler cannot add a node for it.

The usual causes:
- not enough CPU or memory, with the node group already at its maximum size
- no spot capacity for `spot-c6i`
- a PersistentVolumeClaim that cannot bind or is in the wrong AZ
- a scheduling constraint added in a recent deploy

## Alert
```promql
sum by (namespace, pod) (
  kube_pod_status_phase{phase="Pending", namespace=~"checkout|payments|orders|catalog|delivery|identity|edge|messaging"}
) > 0
```
- `for: 10m`, label `severity=ticket`, posted to `#platform-alerts`. It does not page.
- `runbook_url`: `https://runbooks.bc.internal/RB-20`

## Impact
Often there is none, because the other replicas still serve traffic. It becomes serious when:
- an HPA scale-up cannot schedule during Fresh Friday (Fridays 16:00-20:00 UTC)
- a RabbitMQ `mq-prod` pod cannot come back and the cluster runs on two nodes (RB-10)
- the `inventory-sync` CronJob pod stays Pending until InventorySyncJobFailed fires after 45 minutes (RB-14)

## Diagnosis
1. List Pending pods and read the scheduler's reason:
   ```bash
   kubectl get pods -A --field-selector=status.phase=Pending -o wide
   kubectl -n <namespace> describe pod <pod> | sed -n '/Events:/,$p'
   ```
   | `FailedScheduling` message | Meaning |
   |---|---|
   | `0/41 nodes are available: 14 Insufficient cpu, 27 node(s) had untolerated taint {capacity: spot}` | No CPU room on the nodes the pod may use |
   | `pod has unbound immediate PersistentVolumeClaims` | PVC not bound |
   | `node(s) had volume node affinity conflict` | The EBS volume is in a different AZ from every free node |
   | `untolerated taint {node.kubernetes.io/disk-pressure: }` | Nodes under disk pressure (RB-18) |
2. Check what cluster-autoscaler decided:
   ```bash
   kubectl -n kube-system logs deploy/cluster-autoscaler --since=30m | grep -Ei 'scale-up|NotTriggerScaleUp|max node group size'
   kubectl -n kube-system get configmap cluster-autoscaler-status -o yaml
   ```
   `max node group size reached` means the group is at its ceiling. The limits are:
   - `general-m6i`: min 6, max 40
   - `spot-c6i`: min 0, max 30
3. Check spot capacity when the pod targets `spot-c6i`:
   ```bash
   aws eks describe-nodegroup --cluster-name bc-prod-euc1 --nodegroup-name spot-c6i --query 'nodegroup.health'
   ```
   `InsufficientInstanceCapacity` or `UnfulfillableCapacity` means AWS has no spot c6i capacity in that AZ right now.
4. Check PVCs:
   ```bash
   kubectl -n <namespace> get pvc
   kubectl -n <namespace> describe pvc <claim>
   ```
5. Grafana **"Kubernetes / Cluster capacity"** shows requested CPU and memory against allocatable per node group. Above about 85% requested, scale-ups start to queue.
6. If the problem started with a deploy, compare the pod spec with the previous revision: `argocd app history <service>-prod`.

## Mitigation
1. **Bad constraint from a recent deploy** (new nodeSelector, larger requests, required anti-affinity): roll back with Argo CD (RB-23).
2. **Node group at max:** raise the ceiling, then open a `REL` ticket to make the change permanent:
   ```bash
   aws eks update-nodegroup-config --cluster-name bc-prod-euc1 --nodegroup-name general-m6i --scaling-config minSize=6,maxSize=48,desiredSize=<current>
   ```
3. **No spot capacity:** stateless workers tolerate the `capacity=spot:NoSchedule` taint but only prefer spot nodes, so they should fall back to `general-m6i` on their own. If they do not, check that `general-m6i` is not also at its maximum (step 2 above). Spot shortages in `eu-central-1` usually clear within an hour.
4. **PVC or AZ conflict:** do not delete the PVC to "unstick" a StatefulSet. That destroys the data. Make room in the volume's AZ by cordoning and draining a stateless-heavy node there, or escalate to `data-primary` for `mq-prod`.
5. **Disk-pressure or NotReady taints:** fix the nodes with RB-18 or RB-19. The pods schedule once the taint clears.

## Escalation
- Platform capacity problems go to `platform-primary` during business hours. A bad pod spec goes to the owning team.
- Escalate to a page if Pending pods block a scale-up while a customer-facing page is open (for example CheckoutApiLatencyHigh).

## Related
- RB-18 NodeFilesystemSpaceFillingUp
- RB-19 KubeNodeNotReady
- RB-23 Rolling back a deployment with Argo CD
- RB-10 RabbitMQNodeDown and RabbitMQPartitionDetected
- RB-14 InventorySyncJobFailed
