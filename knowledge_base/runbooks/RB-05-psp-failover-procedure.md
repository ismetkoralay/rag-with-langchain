---
doc_id: RB-05
title: "PSP failover: PayNimbus to OrbitPay"
type: runbook
services: [payments-api]
team: payments
alerts: []
related: [RB-04, RB-24, RB-30, RB-26, PM-02]
last_reviewed: 2026-11-20
---
# PSP failover: PayNimbus to OrbitPay

## Overview
Brightcart sends card authorisations to PayNimbus. OrbitPay is a warm backup: the contract and integration are live, but it carries no traffic until the kill switch `ks.payments.psp_failover` is enabled in Unleash (`flags.bc.internal`). With the flag on, payments-api routes new card authorisations to OrbitPay. Captures and refunds for payments authorised on PayNimbus stay on PayNimbus and are retried once it recovers.

This runbook was rewritten after INC-2026-007, where the failover took 23 minutes because the OrbitPay API key had expired.

## When to use
- RB-04 shows a PSP problem: `PN-503`/`PN-504` above 20% of attempts for 3 minutes, or sustained `PN-429` while our request rate is normal.
- PayNimbus confirms an incident on `status.paynimbus.example`.
- The monthly failover drill (first Tuesday of the month, 10:00 UTC, REL-234).

Do not fail over for `BC-*` error codes; those are our own bugs and OrbitPay will fail the same way. Automatic failover (REL-235, PN-5xx > 20% for 3 minutes) is still in progress, so failover is manual.

## Impact
New authorisations go to OrbitPay. Customers may see an OrbitPay-branded 3-D Secure page. OrbitPay fees are higher, so fail back as soon as PayNimbus is healthy.

## Diagnosis
Pre-flight checks. Do all three before touching the flag; they take about 2 minutes.

1. **OrbitPay key age.** OrbitPay keys expire 90 days after creation.
   ```bash
   aws secretsmanager describe-secret --region eu-central-1 \
     --secret-id prod/payments/orbitpay-api-key --query 'LastChangedDate'
   ```
   Older than 90 days means the key is expired: rotate it first (RB-30).
2. **Synthetic check (REL-233).** A test authorisation runs against OrbitPay every 5 minutes. `payments_synthetic_auth_success{psp="orbitpay"}` must be 1 for the last 3 runs (panel "OrbitPay synthetic auth" on **Payments / PSP Health**).
3. **Live call from a payments-api pod:**
   ```bash
   kubectl -n payments exec deploy/payments-api -- sh -c \
     'curl -s -o /dev/null -w "%{http_code}\n" -H "Authorization: Bearer $ORBITPAY_API_KEY" https://api.orbitpay.example/v2/health'
   ```
   `200` is good. `401` with body `api_key_expired` means stop and rotate the key.

## Mitigation
### Fail over
1. Post "Enabling ks.payments.psp_failover" in the incident channel. During the Fresh Friday freeze (Fridays 14:00-20:00 UTC) the IC must approve.
2. Enable the flag in the Unleash UI (`ks.payments.psp_failover`, environment `production`, On) or with the API:
   ```bash
   curl -X POST -H "Authorization: $UNLEASH_ADMIN_TOKEN" \
     https://flags.bc.internal/api/admin/projects/kill-switches/features/ks.payments.psp_failover/environments/production/on
   ```
3. payments-api polls Unleash every 15 seconds, so traffic moves within about a minute.

### Verify
- **Payments / PSP Health**, panel "Auth attempts by PSP": `psp="orbitpay"` takes all new attempts; `psp="paynimbus"` drops to captures and refunds only.
- Auth success (excluding `PN-402`) is back above 99% within 5 minutes.
- Loki: `{namespace="payments", app="payments-api"} |= "psp=orbitpay"` shows `outcome=success`.
- If OrbitPay returns 401, or success has not recovered after 5 minutes, turn the flag off again and escalate.

### Fail back
1. Wait until PayNimbus marks its incident resolved and `payments_synthetic_auth_success{psp="paynimbus"}` has been 1 for 30 minutes.
2. Avoid failing back during the Fresh Friday peak; inside the freeze the IC must approve.
3. Turn the flag off (UI, or the same API call ending in `/off`).
4. Watch **Payments / PSP Health** for 15 minutes: traffic back on `psp="paynimbus"`, `PN-503`/`PN-504` below 1%. If errors return, enable the flag again.
5. Post the failover start and end times in `#team-payments`; Finance needs them for OrbitPay settlement.

## Escalation
- `payments-primary` decides on failover; card auth success below 80% for more than 5 minutes is SEV1 and needs an IC (RB-26).
- OrbitPay problems: P1 ticket at `support.orbitpay.example`.
- Unleash unreachable: page `platform-primary`.

## Related
- RB-04 PaymentsAuthFailureRateHigh
- RB-24 Using kill switches (Unleash)
- RB-30 Rotating secrets, API keys and JWT signing keys
- PM-02 (INC-2026-007)
