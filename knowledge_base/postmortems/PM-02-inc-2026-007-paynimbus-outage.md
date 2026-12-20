---
doc_id: PM-02
title: "INC-2026-007: PayNimbus outage; failover delayed by an expired OrbitPay key"
type: postmortem
incident_id: INC-2026-007
incident_date: 2026-02-14
severity: SEV1
duration_minutes: 38
services: [payments-api, checkout-api]
team: payments
alerts: [PaymentsAuthFailureRateHigh]
related: [RB-04, RB-05, RB-30, RB-26]
---
# INC-2026-007: PayNimbus outage; failover delayed by an expired OrbitPay key

## Summary
On Saturday 2026-02-14, between 17:42 and 18:20 UTC, our primary PSP PayNimbus had a regional outage and answered a large share of card authorisations with `PN-503` (unavailable) and `PN-504` (timeout). Card auth success, excluding issuer declines, fell from its usual 99.7% to a low of 61%. Customers could fill their carts but could not pay.

The IC approved a failover to OrbitPay at 17:57. Failover with kill switch `ks.payments.psp_failover` normally takes about a minute; it took 23 minutes, because the OrbitPay API key in `prod/payments/orbitpay-api-key` had expired four days earlier and every OrbitPay request returned HTTP 401.

## Impact
- 38 minutes of degraded card payments; success below 80% for about 30 minutes (SEV1).
- About 3,400 failed card authorisations after client retries; about 1,150 orders were never completed.
- No double charges and no data loss.

## Timeline (UTC)
- 17:42 - PayNimbus starts returning `PN-503` and `PN-504` for about 30% of authorisations.
- 17:48 - Card auth success drops below 80%.
- 17:52 - PaymentsAuthFailureRateHigh fires (failures excluding `PN-402` > 5% for 10m) and pages `payments-primary`.
- 17:54 - On-call acks. **Payments / PSP Health** shows only `PN-503`/`PN-504` on `psp="paynimbus"`, PSP latency p95 above 9 s. `status.paynimbus.example` is still green.
- 17:56 - `/incident new`; channel `#inc-20260214-paynimbus-outage`; SEV1 declared, IC from `incident-commanders`.
- 17:57 - IC approves failover. On-call enables `ks.payments.psp_failover` for 10% of traffic first.
- 17:58 - Every OrbitPay request fails with HTTP 401 `api_key_expired`. Auth success reaches its low of 61%. Flag turned off at 17:59.
- 18:03 - Status page updated. The key was last changed on 2025-11-12; OrbitPay keys expire after 90 days, so it expired on 2026-02-10.
- 18:05 - PayNimbus acknowledges an EU incident on its status page.
- 18:09 - The Payments engineering manager, one of two people with OrbitPay dashboard admin access, joins.
- 18:12 - New OrbitPay key created and stored with `aws secretsmanager put-secret-value`.
- 18:14 - ExternalSecret `orbitpay-api-key` force-synced; `kubectl -n payments rollout restart deploy/payments-api`.
- 18:18 - Restart complete. Flag enabled for 10%, then 100% a minute later; OrbitPay authorisations succeed.
- 18:20 - Auth success back at 99.1%. Incident mitigated.
- 20:25 - Failback: flag turned off after 30 minutes of clean PayNimbus test transactions.

## Root cause
The trigger was outside our control: according to PayNimbus's incident report, a failed network change in their EU region made their authorisation API unavailable or slow for about two hours. Our plan for this event, OrbitPay, did not work when we needed it.

OrbitPay API keys expire 90 days after creation, which is why we rotate them quarterly. The rotation was a recurring ticket on the Payments board. The January ticket was closed by mistake during a backlog clean-up. Because OrbitPay carries no traffic outside a failover, nothing used the key, and nothing told us it had expired. The last failover test was in October 2025, with the previous key. RB-05 at the time had no step to check the key before flipping the flag, so we discovered the problem by sending real customer payments to OrbitPay.

## Detection
PaymentsAuthFailureRateHigh fired after 10 minutes, as its `for: 10m` intends. PayNimbus updated its status page only after 23 minutes, so our alert was the first signal.

## Resolution and recovery
We created a new OrbitPay key, stored it in Secrets Manager, forced the External Secrets sync, restarted payments-api and enabled `ks.payments.psp_failover` again. Auth success recovered within a minute. We failed back to PayNimbus at 20:25, after PayNimbus resolved its incident at 19:40.

## What went well
- Error codes ruled out our own bug within two minutes.
- Enabling the flag for 10% first limited the damage when OrbitPay failed.
- Status page and `#exec-incidents` updates were on time.

## What went poorly
- The backup PSP had an expired credential and no check would have told us.
- Only two people could create OrbitPay keys, and neither was on call.

## Action items
| ID | Action | Owner | Due | Status |
|---|---|---|---|---|
| REL-233 | Synthetic OrbitPay test authorisation every 5 minutes (`payments_synthetic_auth_success{psp="orbitpay"}`), failures posted to `#team-payments` | Payments | 2026-03-06 | Done |
| REL-234 | Monthly PSP failover drill, first Tuesday of the month at 10:00 UTC; RB-05 gets a pre-flight key check | Payments | 2026-03-03 | Done |
| REL-235 | Automatic failover to OrbitPay when PayNimbus 5xx (`PN-503`/`PN-504`) exceeds 20% for 3 minutes | Payments | 2027-01-31 | In progress |

## Lessons learned
A backup that never carries traffic decays silently. Its credentials expire and the first real test happens at the worst moment. We now treat OrbitPay as a production dependency even when it is idle: it is exercised every 5 minutes by a synthetic authorisation and every month by a real failover drill, and RB-05 starts with a pre-flight check instead of the flag. Every secret with an expiry date needs an owner and an automated check, not a ticket that can be closed by accident.
