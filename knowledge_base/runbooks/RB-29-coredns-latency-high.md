---
doc_id: RB-29
title: CoreDNSLatencyHigh
type: runbook
services: [coredns]
team: platform
alerts: [CoreDNSLatencyHigh]
related: [RB-03, RB-16, RB-19, RB-23, RB-26]
last_reviewed: 2026-11-10
---
# CoreDNSLatencyHigh

## Overview
CoreDNS is slow or returning SERVFAIL, so every service in `bc-prod-euc1` resolves names slowly or not at all.

CoreDNS runs as Deployment `coredns` in `kube-system`, installed as the EKS add-on, with at least 4 replicas spread across AZs. It answers `cluster.local` names itself. Everything else goes to the VPC resolver, including the private Route53 zone `bc.internal` (`orders-db.bc.internal`, `session-cache.bc.internal`) and external PSP hosts. The Corefile uses `cache 30`.

## Alert
```promql
histogram_quantile(0.99, sum by (le) (rate(coredns_dns_request_duration_seconds_bucket{job="coredns"}[5m]))) > 0.25
or
sum(rate(coredns_dns_responses_total{job="coredns", rcode="SERVFAIL"}[5m]))
  / sum(rate(coredns_dns_responses_total{job="coredns"}[5m])) > 0.01
```
- p99 above 250 ms, or SERVFAIL ratio above 1%. `for: 5m`, label `severity=page`, routed to PagerDuty `platform-primary`.
- `runbook_url`: `https://runbooks.bc.internal/RB-29`

## Impact
DNS problems rarely look like DNS problems. You usually see them first as other alerts:
- CheckoutApiLatencyHigh (RB-03) or EdgeGateway5xxSpike (RB-16)
- connection timeouts to PgBouncer and Redis
- `UnknownHostException` in the Java services

If several unrelated services degrade at once, check this dashboard first.

## Diagnosis
1. Grafana **"CoreDNS"** dashboard. Check the panels **"Requests by rcode"**, **"Request duration p99"**, **"Cache hit ratio"** and **"Forward request duration"**.
   - High forward latency with normal local latency means the upstream VPC resolver is the problem.
   - A NXDOMAIN rate far above normal usually means search-domain expansion (step 5).
2. Pod health:
   ```bash
   kubectl -n kube-system get pods -l k8s-app=kube-dns -o wide
   kubectl -n kube-system top pods -l k8s-app=kube-dns
   ```
   Restarts, or pods packed onto one or two nodes, are suspicious.
3. Logs:
   ```bash
   kubectl -n kube-system logs -l k8s-app=kube-dns --since=15m --max-log-requests=10 | grep -E 'ERROR|timeout' | head -40
   ```
   A typical upstream failure looks like `[ERROR] plugin/errors: 2 api.paynimbus.example. A: read udp 10.40.3.17:45122->10.40.0.2:53: i/o timeout`.
4. Check the VPC resolver packet limit. The resolver accepts 1024 packets per second per ENI. Open a session on a node that runs a CoreDNS pod (`aws ssm start-session --target <instance-id>`) and run:
   ```bash
   ethtool -S eth0 | grep linklocal_allowance_exceeded
   ```
   If the counter increases between runs, packets are being dropped at the limit.
5. Check search-domain amplification. With the default `ndots:5`, a lookup of `api.paynimbus.example` first tries 3-4 `*.svc.cluster.local` suffixes. A new client that resolves on every request can multiply the query rate. Compare `sum by (type) (rate(coredns_dns_requests_total[5m]))` with the same time last week.
6. Probe from inside the cluster:
   ```bash
   kubectl -n default run dnsprobe --rm -it --image=nicolaka/netshoot -- dig +stats payments-api.payments.svc.cluster.local
   ```
   Then run `dig +stats orders-db.bc.internal` in the same pod.

## Mitigation
1. **Scale CoreDNS out.** This also spreads queries over more ENIs:
   ```bash
   kubectl -n kube-system scale deploy coredns --replicas=8
   ```
   Make it permanent with `replicaCount` in the EKS add-on configuration, otherwise the add-on reverts it.
2. **One client floods DNS after a deploy:** roll that service back (RB-23). Then ask the owning team to use FQDNs with a trailing dot, or `dnsConfig.options` with `ndots: "2"`.
3. **Stuck or overloaded pods:**
   ```bash
   kubectl -n kube-system rollout restart deploy/coredns
   ```
   Do this only once scaling out has not helped. It briefly reduces capacity.
4. **Upstream or Route53 problem** (forward latency high, local latency fine): check the AWS Health Dashboard for `eu-central-1`. There is little to fix on our side, so declare an incident if customer alerts are firing.

## Escalation
- Owner: `platform-primary`. Owning teams handle the affected services.
- If checkout or payments is degraded, declare an incident with `/incident new` (RB-26).

## Related
- RB-03 CheckoutApiLatencyHigh
- RB-16 EdgeGateway5xxSpike
- RB-19 KubeNodeNotReady
- RB-23 Rolling back a deployment with Argo CD
- RB-26 Incident response and severity levels
