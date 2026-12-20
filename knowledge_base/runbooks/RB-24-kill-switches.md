---
doc_id: RB-24
title: Using kill switches (Unleash)
type: runbook
services: [checkout-api, payments-api, catalog-search-api, notification-worker]
team: platform
alerts: []
related: [RB-05, RB-26, RB-23, RB-03, RB-11, RB-13, PM-02, PM-11, PM-15]
last_reviewed: 2026-12-08
---
# Using kill switches (Unleash)

## Overview
Kill switches are Unleash feature flags with the prefix `ks.` that switch off a risky feature or dependency at runtime, without a deploy. Unleash runs at `https://flags.bc.internal` and is operated by the Platform team. All kill switches live in the Unleash project `kill-switches`, environment `production`.

Kill switches are inverted compared with normal flags: **enabling** a `ks.` flag turns the feature **off** (for `ks.payments.psp_failover`, it turns failover on). Services poll Unleash every 15 seconds, so a toggle takes effect within about 30 seconds, with no restart.

## When to use
- A degraded dependency is hurting a more important path, for example slow search making checkout slow.
- In a SEV1 or SEV2, if a kill switch covers the failing path, toggling it is the first mitigation. It is faster and safer than a rollback (RB-23).
- Toggles are not deploys, so they are allowed during the Fresh Friday freeze (Fridays 14:00-20:00 UTC). They must still be announced.

## Impact
| Kill switch | Enabling it | Owner (team / rotation) | Used in |
|---|---|---|---|
| `ks.checkout.recommendations` | Hides the "you might have forgotten" widget in checkout and removes checkout-api's synchronous call to catalog-search-api | Checkout / `checkout-primary` | INC-2026-055 |
| `ks.payments.psp_failover` | Routes card authorisations from PayNimbus to OrbitPay | Payments / `payments-primary` | INC-2026-007 |
| `ks.search.fuzzy` | Disables fuzzy matching in catalog search | Discovery / `discovery-primary` | INC-2026-055 |
| `ks.notifications.sms` | Pauses all outbound SMS (TextBeam); email via SES continues | Delivery / `delivery-primary` | INC-2026-040 |
| `ks.delivery.slot_booking` | Hides same-day delivery slots | Delivery / `delivery-primary` | - |

Every switch has a cost: lost recommendation revenue, worse search results, no SMS courier updates, fewer delivery options. Before enabling `ks.payments.psp_failover`, check that OrbitPay works (RB-05). In INC-2026-007 the failover took 23 minutes because the OrbitPay API key had expired.

## Diagnosis
1. Check the current state of all kill switches before changing anything:
   ```bash
   curl -s -H "Authorization: $UNLEASH_TOKEN" \
     https://flags.bc.internal/api/admin/projects/kill-switches/features \
     | jq -r '.features[] | .name + " " + (.environments[] | select(.name=="production") | .enabled | tostring)'
   ```
   `UNLEASH_TOKEN` is your Unleash personal access token (Profile -> Personal API tokens).
2. Look at the Unleash event log (Admin -> Event log). A switch that someone forgot to turn back off is a common cause of "feature missing" reports.
3. Confirm the switch covers the failing path, for example a Tempo trace that shows checkout-api waiting on catalog-search-api.

## Mitigation
1. Announce in the incident channel **before** toggling: which switch, on or off, and why. Outside an incident, announce in `#incidents`. The Scribe adds every toggle to the timeline.
2. Toggle it in the UI: `https://flags.bc.internal` -> project `kill-switches` -> the flag -> `production` toggle. Or use the Admin API:
   ```bash
   # enable the kill switch (feature OFF)
   curl -X POST -H "Authorization: $UNLEASH_TOKEN" \
     https://flags.bc.internal/api/admin/projects/kill-switches/features/ks.checkout.recommendations/environments/production/on
   # disable the kill switch (feature back ON)
   curl -X POST -H "Authorization: $UNLEASH_TOKEN" \
     https://flags.bc.internal/api/admin/projects/kill-switches/features/ks.checkout.recommendations/environments/production/off
   ```
3. Verify on the service dashboard within 2 minutes. In INC-2026-055, enabling `ks.checkout.recommendations` brought checkout p95 from 1.9 s back to 310 ms.
4. Turn the switch back off only when the owning team confirms the fix is deployed, and announce that too. A switch left enabled for more than 24 hours needs a REL Jira ticket with an owner.

Who may toggle:
- The on-call engineer of the owning team, for that team's switches.
- The IC during a SEV1 or SEV2, for any switch. The IC tells the owning team.
- Anyone else needs approval from the owning team's on-call or the IC. Production toggle rights in Unleash are limited to the `oncall-prod` group.

## Escalation
- `flags.bc.internal` unreachable or the API returns 5xx: page `platform-primary`. Services keep the last flag values they fetched, so switches cannot change until Unleash is back.
- Switch enabled but no effect after 2 minutes: page the owning team's rotation.
- PSP failover problems: follow RB-05 and page `payments-primary`.

## Related
- RB-05 PSP failover: PayNimbus to OrbitPay
- RB-03 CheckoutApiLatencyHigh, RB-13 SearchLatencyHigh, RB-11 NotificationDeliveryFailureRateHigh
- RB-23 Rolling back a deployment with Argo CD
- RB-26 Incident response and severity levels
- PM-02 INC-2026-007, PM-11 INC-2026-040, PM-15 INC-2026-055
