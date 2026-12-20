---
doc_id: PM-01
title: "INC-2026-003: Checkout outage caused by an expired wildcard TLS certificate"
type: postmortem
incident_id: INC-2026-003
incident_date: 2026-01-23
severity: SEV1
duration_minutes: 47
services: [edge-gateway, checkout-api]
team: platform
alerts: [CertificateExpiringSoon, EdgeGateway5xxSpike]
related: [RB-17, RB-16]
---
# INC-2026-003: Checkout outage caused by an expired wildcard TLS certificate

## Summary
On Friday 2026-01-23 at 06:41 UTC the wildcard certificate `*.brightcart.example`, stored in secret `edge-tls-wildcard` in namespace `edge`, expired. From that moment every new TLS connection to `www.brightcart.example` and `api.brightcart.example` failed with a certificate error, so customers could not browse, log in or check out on web or app until 07:28, a total of 47 minutes.

The certificate had not renewed because cert-manager could no longer complete its DNS-01 challenges: a Terraform clean-up PR had removed the Route53 permission it relies on. Renewal had been failing since 2025-12-26, and the warning that fired 14 days before expiry was posted to a Slack channel that nobody read any more. We restored the permission, forced a renewal with `cmctl renew`, and service recovered without restarting edge-gateway.

## Impact
- 47 minutes (06:41-07:28) in which new connections to web and app failed.
- About 18,400 failed checkout attempts, counted from web and app client telemetry.
- Around 1,300 Customer Support contacts.
- No data loss and no security exposure.

## Timeline (UTC)
- 2025-12-26 - first failed renewal of `edge-tls-wildcard`; cert-manager keeps retrying with backoff.
- 2026-01-09 - CertificateExpiringSoon (14-day ticket) fires and is posted to `#team-edge-legacy`. Nobody reads it.
- 2026-01-23 06:41 - the certificate expires; edge request rate drops by about 70% within 3 minutes.
- 06:52 - Customer Support reports "your connection is not private" errors in `#incidents`.
- 06:55 - Platform on-call paged manually through PagerDuty (`platform-primary`); acked at 06:57.
- 06:59 - IC declares SEV1; `/incident new` creates `#inc-20260123-expired-cert`.
- 07:04 - `openssl s_client` against `api.brightcart.example` shows `notAfter=Jan 23 06:41:12 2026 GMT`.
- 07:06 - first status page update on `status.brightcart.example`.
- 07:09 - `cmctl status certificate edge-tls-wildcard -n edge` shows the DNS-01 challenge failing with Route53 `AccessDenied` for `route53:ChangeResourceRecordSets`.
- 07:15 - cause traced to the Terraform clean-up PR that edited IAM role `cert-manager-route53`.
- 07:20 - permission restored through the break-glass IAM role; revert PR merged afterwards.
- 07:22 - `cmctl renew edge-tls-wildcard -n edge`.
- 07:25 - new certificate issued, Certificate `READY=True`; edge-gateway loads it through SDS.
- 07:28 - handshakes succeed and traffic returns to normal. Impact ends.
- 08:10 - status page resolved; incident closed.

## Root cause
cert-manager renews the wildcard certificate with a DNS-01 challenge: it writes a TXT record `_acme-challenge.brightcart.example` into Route53 using the IAM role `cert-manager-route53`. In December a Terraform clean-up PR that removed unused IAM statements also removed `route53:ChangeResourceRecordSets` on the `brightcart.example` hosted zone. The statement looked unused because it is only exercised during renewals, roughly every 60 days.

From 2025-12-26 every renewal attempt failed with `AccessDenied`. The Certificate resource showed `Ready=False` for 28 days, but nothing alerted on that state. The only signal was the CertificateExpiringSoon ticket at 14 days, and its Alertmanager route still matched `team="edge"` and posted to `#team-edge-legacy`, a channel left over from when the Edge team was merged into Platform. There was no paging threshold, so the certificate expired without anyone being told.

## Detection
Detection was manual: Customer Support raised it 11 minutes after impact began. EdgeGateway5xxSpike did not fire, because clients failed the TLS handshake before Envoy saw any HTTP request, so no 5xx was ever recorded; the request rate simply dropped. The 14-day CertificateExpiringSoon ticket did fire correctly on 2026-01-09, but into a dead channel.

## Resolution and recovery
We restored the IAM permission, forced a renewal with `cmctl renew edge-tls-wildcard -n edge` and checked the served certificate with `openssl s_client` from outside the cluster. edge-gateway picked up the new secret through SDS, so no restart was needed.

## What went well
- Once paged, diagnosis took about 12 minutes; `cmctl status` pointed straight at Route53.
- The break-glass IAM process worked.

## What went poorly
- 28 days of failing renewals with no visible signal.
- The warning went to a disbanded channel, and there was no page before expiry.
- The 5xx-based edge alert is blind to TLS failures.

## Action items
| ID | Action | Owner | Due | Status |
|---|---|---|---|---|
| REL-201 | Route CertificateExpiringSoon to `platform-primary` (page) and `#platform-alerts` (ticket); remove `#team-edge-legacy` routes | Platform | 2026-01-30 | Done |
| REL-202 | Page when a certificate expires in less than 3 days | Platform | 2026-01-30 | Done |
| REL-203 | CI test that the cert-manager IAM policy still allows `route53:ChangeResourceRecordSets` on the hosted zone | Platform | 2026-02-27 | Done |

## Lessons learned
Certificates fail slowly and then all at once: the system gave us four weeks of warning, but every warning went somewhere nobody looked. Alert routing has to follow team changes, and any alert that protects against a total outage needs a paging threshold, not only a ticket. A clean-up change can be as dangerous as a feature change when the permission it removes is used only rarely. Finally, an expired certificate makes traffic disappear rather than fail, so responders should check the served certificate whenever traffic drops without errors.
