---
doc_id: RB-16
title: EdgeGateway5xxSpike
type: runbook
services: [edge-gateway]
team: platform
alerts: [EdgeGateway5xxSpike]
related: [RB-01, RB-02, RB-03, RB-13, RB-17, PM-01, RB-23]
last_reviewed: 2026-11-23
---
# EdgeGateway5xxSpike

## Overview
edge-gateway is the Envoy ingress in namespace `edge`, behind an AWS NLB, serving `www.brightcart.example` and `api.brightcart.example`. This alert counts every 5xx returned to clients, whoever generated it. The first job is to decide **who produced the 5xx**: an upstream service (then use that service's runbook, e.g. RB-01 for checkout-api) or Envoy itself (response flags such as `UH`, `UF`, `UT`).

## Alert
```promql
sum(rate(envoy_http_downstream_rq_xx{namespace="edge", envoy_http_conn_manager_prefix="ingress_https", envoy_response_code_class="5"}[5m]))
/
sum(rate(envoy_http_downstream_rq_total{namespace="edge", envoy_http_conn_manager_prefix="ingress_https"}[5m]))
> 0.01
```
- Edge 5xx ratio above 1%, `for: 5m`.
- `severity=page`, PagerDuty `platform-primary`.

## Impact
Customers see errors on web and app. Check which upstreams fail: if checkout paths are affected, treat it as a possible SEV1.

## Diagnosis
1. Grafana **Edge / Envoy Overview**, panels "5xx by upstream cluster" and "5xx by response flag".
2. Break the errors down in Loki:
   ```logql
   sum by (response_flags, upstream_cluster) (
     count_over_time({namespace="edge", app="edge-gateway"} | json | response_code >= 500 [5m]))
   ```
3. Read the result with this table:

   | response_flags / response_code_details | Meaning | Next |
   |---|---|---|
   | `-` (no flag), 500/502/503 from the upstream | the service itself returned 5xx | that service's runbook (RB-01 for checkout-api) |
   | `UH` / `no_healthy_upstream` | no ready endpoints for the cluster | `kubectl -n <ns> get endpoints <svc>`; usually a crashloop or failed rollout (RB-02) |
   | `UF` / `upstream_reset_before_response_started{connection_failure}` | could not connect to an upstream pod | pods killed without draining, node problems, NetworkPolicy change |
   | `UC` / `upstream_reset_before_response_started{connection_termination}` | upstream closed the connection | keep-alive timeout mismatch, pods terminating |
   | `UT` / `upstream_response_timeout` (504) | the 15 s route timeout was hit | slow upstream: RB-03, RB-13 |
   | `upstream_reset_before_response_started{connection_failure,TLS_error:...}` | TLS to an upstream that uses TLS failed | check that upstream's certificate |

4. Inspect Envoy directly:
   ```bash
   kubectl -n edge port-forward deploy/edge-gateway 9901:9901
   curl -s localhost:9901/clusters | grep -E 'health_flags|cx_connect_fail'
   ```
5. If **all** upstream clusters fail at once, suspect edge-gateway itself: `argocd app history edge-gateway-prod`, `kubectl -n edge get pods -o wide`, and the NLB target health.

**Client-side TLS problems do not raise this alert.** If the edge certificate is expired or wrong, clients fail the handshake before sending a request, so no 5xx is recorded. Instead the request rate drops and `envoy_listener_ssl_connection_error` rises (panel "TLS handshake errors"). That is why this alert stayed silent in INC-2026-003 (PM-01). Check the served certificate and follow RB-17. JWT problems (for example an unknown `kid`) return 401, not 5xx.

## Mitigation
1. **Upstream-generated 5xx**: page the owning rotation and follow its runbook. Restarting edge-gateway does not help.
2. **`UH`/`UF` for one service**: fix that service; roll it back per RB-23 if a release caused it.
3. **edge-gateway release**:
   ```bash
   argocd app set edge-gateway-prod --sync-policy none
   argocd app history edge-gateway-prod
   argocd app rollback edge-gateway-prod <history-id>
   ```
4. **One bad edge pod** (errors from one pod only): `kubectl -n edge delete pod <pod>`. The HPA keeps at least 4 replicas.

## Escalation
`platform-primary` -> secondary after 10 minutes -> engineering manager after 20 minutes. Questions in `#team-platform`.

## Related
RB-01, RB-02, RB-03, RB-13 (upstream runbooks), RB-17 CertificateExpiringSoon, PM-01 (INC-2026-003), RB-23 rollback.
