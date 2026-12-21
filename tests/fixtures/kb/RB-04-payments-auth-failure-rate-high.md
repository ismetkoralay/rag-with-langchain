---
doc_id: RB-04
title: PaymentsAuthFailureRateHigh
type: runbook
services: [payments-api]
team: payments
alerts: [PaymentsAuthFailureRateHigh]
related: [RB-05, RB-07, RB-23, RB-26, PM-02, PM-13]
last_reviewed: 2026-11-04
---
# PaymentsAuthFailureRateHigh

## Overview
payments-api authorises every card payment for checkout-api. The primary PSP is PayNimbus; OrbitPay is the backup and only carries traffic when the kill switch `ks.payments.psp_failover` is on. This alert means card authorisations are failing for reasons other than the customer's bank saying no. The first question is always: is it the PSP or is it us? The answer decides between a PSP failover (RB-05) and a rollback (RB-23).

## Alert
```promql
sum(rate(payments_card_auth_total{outcome="failure", error_code!="PN-402"}[5m]))
/
sum(rate(payments_card_auth_total{error_code!="PN-402"}[5m]))
> 0.05
```
- Fires when more than 5% of authorisations fail, excluding `PN-402`, for 10 minutes (`for: 10m`).
- Label `severity=page`; Alertmanager routes it to PagerDuty rotation `payments-primary`.
- `runbook_url`: `https://runbooks.bc.internal/RB-04`

`PN-402` (issuer declined) is excluded on purpose: insufficient funds, blocked or expired cards are decided by the cardholder's bank. Our normal issuer decline rate is 3-4% and it is not part of the SLO (card auth success >= 99.5% excluding issuer declines).

## Impact
Customers cannot pay; checkout shows "Payment could not be completed". Card auth success below 80% for more than 5 minutes is SEV1; 80-95% is SEV2 (RB-26).

## Diagnosis
1. Open Grafana dashboard **Payments / PSP Health** and check the panels "Auth success rate (excl. PN-402)", "Failures by error_code" and "PSP latency p95".
2. Break failures down by PSP and error code:
   ```promql
   sum by (psp, error_code) (rate(payments_card_auth_total{outcome="failure"}[5m]))
   ```
3. Classify the dominant code:

| error_code | Meaning | Whose problem |
|---|---|---|
| `PN-503` | PayNimbus unavailable | PSP |
| `PN-504` | PayNimbus timeout | PSP |
| `PN-429` | PayNimbus rate limit | PSP, unless our request rate jumped (retry storm) |
| `BC-DB-TIMEOUT` | payments-api could not get a database connection | Us, see RB-07 |
| `BC-INTERNAL` | unhandled exception in payments-api | Us, usually a release |
| `PN-402` only | issuer declines | Nobody; excluded from this alert |

4. A PSP outage shows up only on `psp="paynimbus"`, together with rising PSP latency, and often on `status.paynimbus.example` (which can lag by 20 minutes or more). Our own bug shows `BC-*` codes and usually starts right after a release.
5. Check for a recent release: `argocd app history payments-api-prod`.
6. For `PN-429`, compare our request rate with the same time last week: `sum(rate(payments_card_auth_total[1m]))`. A doubled rate means clients are retrying; fix the retries first.
7. Read the failures in Grafana Explore (Loki):
   ```logql
   {namespace="payments", app="payments-api"} |= "card_auth" | json | outcome="failure"
   ```

## Mitigation
1. **PSP problem** (`PN-503`/`PN-504` above 20% of attempts for 3 minutes, or PayNimbus confirms an incident): fail over to OrbitPay with RB-05. Run the OrbitPay pre-flight check first; in INC-2026-007 the failover took 23 minutes because the OrbitPay API key had expired.
2. **Our bug after a release**: roll back with RB-23. Do not fail over; OrbitPay cannot fix a payments-api bug.
3. **`BC-DB-TIMEOUT`**: follow RB-07. In INC-2026-047 the PSPs were healthy and the failures came from `pgbouncer-payments` saturation during a flash sale.
4. **Retry storm causing `PN-429`**: stop the retries at the caller (checkout-api) before considering failover.

## Escalation
- `payments-primary` acks within 5 minutes; PagerDuty escalates to the secondary after 10 minutes and to the engineering manager on call after 20 minutes.
- SEV1/SEV2: run `/incident new` in Slack and get an IC from `incident-commanders`. SEV1 needs a status page update within 15 minutes and a post in `#exec-incidents`.
- PayNimbus: open a P1 ticket at `support.paynimbus.example` and post the ticket number in the incident channel.
- Team coordination: `#team-payments`.

## Related
- RB-05 PSP failover: PayNimbus to OrbitPay
- RB-07 PgBouncerClientWaitHigh
- RB-23 Rolling back a deployment with Argo CD
- RB-26 Incident response and severity levels
- PM-02 (INC-2026-007), PM-13 (INC-2026-047)
