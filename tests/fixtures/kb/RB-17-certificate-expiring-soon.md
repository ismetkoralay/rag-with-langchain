---
doc_id: RB-17
title: CertificateExpiringSoon
type: runbook
services: [edge-gateway]
team: platform
alerts: [CertificateExpiringSoon]
related: [PM-01, RB-16]
last_reviewed: 2026-09-08
---
# CertificateExpiringSoon

## Overview
cert-manager issues TLS certificates from Let's Encrypt using DNS-01 challenges in Route53. The critical one is the wildcard `*.brightcart.example` in secret `edge-tls-wildcard` (namespace `edge`), which edge-gateway serves for `www` and `api`. Renewal starts 30 days before expiry, so when this alert fires, renewal has already been failing for at least 16 days.

## Alert
```promql
(certmanager_certificate_expiration_timestamp_seconds - time()) < 14 * 86400   # ticket
(certmanager_certificate_expiration_timestamp_seconds - time()) < 3 * 86400    # page
```
- Below 14 days: `severity=ticket`, posted to `#platform-alerts`.
- Below 3 days: `severity=page`, PagerDuty `platform-primary`.
- The 3-day page and the current routing were added after INC-2026-003 (PM-01). Before that the ticket went to a channel nobody read and there was no page (REL-201, REL-202).

## Impact
None until expiry. When `edge-tls-wildcard` expires, every new TLS connection to `www.brightcart.example` and `api.brightcart.example` fails: checkout is unavailable, SEV1. EdgeGateway5xxSpike does not fire for this (RB-16).

## Diagnosis
1. Which certificate, and how long is left:
   ```bash
   kubectl get certificate -A
   cmctl status certificate edge-tls-wildcard -n edge
   ```
2. What clients actually receive:
   ```bash
   echo | openssl s_client -connect api.brightcart.example:443 -servername api.brightcart.example 2>/dev/null \
     | openssl x509 -noout -subject -enddate
   ```
3. Where renewal is stuck:
   ```bash
   kubectl -n edge get certificaterequest,order,challenge
   kubectl -n edge describe challenge <name>
   kubectl -n cert-manager logs deploy/cert-manager --since=2h | grep -iE 'route53|acme|error'
   ```
   Typical reasons:
   - `AccessDenied ... route53:ChangeResourceRecordSets`: IAM role `cert-manager-route53` (IRSA) lost its permission on the hosted zone. This caused INC-2026-003.
   - `urn:ietf:params:acme:error:rateLimited`: Let's Encrypt rate limit; wait, and look for a retry loop.
   - ClusterIssuer not ready: `kubectl describe clusterissuer letsencrypt-prod-dns01`.
4. Grafana **Platform / cert-manager**, panels "Days until expiry" and "Certificate ready status".

## Mitigation
1. Fix the cause. For IAM, restore the Route53 permission (REL-203 now tests this policy in CI, so a removal should fail the build).
2. Trigger renewal now instead of waiting for cert-manager's backoff:
   ```bash
   cmctl renew edge-tls-wildcard -n edge
   kubectl -n edge get certificate edge-tls-wildcard -w   # wait for READY=True
   ```
3. edge-gateway reloads the secret through SDS within about a minute. If `openssl s_client` still shows the old date after 5 minutes, run `kubectl -n edge rollout restart deploy/edge-gateway`.
4. If the certificate has already expired, declare SEV1 with `/incident new` first, then do steps 1-3.

## Escalation
`platform-primary` -> secondary after 10 minutes -> engineering manager after 20 minutes. IAM changes outside business hours use the break-glass role. Questions in `#team-platform`.

## Related
PM-01 (INC-2026-003), RB-16 EdgeGateway5xxSpike.
